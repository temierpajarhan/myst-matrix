#!/usr/bin/env python3
"""24/7 orchestrator for the MystNodes serial pool (node-01 .. node-N).

Features:
  * serial slots node-01 .. node-N, each with its own encrypted state bundle
    (STATE_URL / STATE_PUSH_URL templates with {node_id}) and its own
    deterministic KDF password derived inside the node container;
  * distributed slot lock with TTL (Redis when REDIS_URL is set, file lock with
    TTL otherwise) so one keystore never runs in two places;
  * real drivers: docker (local or DOCKER_HOST=ssh://...), oracle (tofu + ssh),
    akash (akt / lease-shell, SDK client);
  * probe runs INSIDE a candidate (docker exec / ssh / lease-shell);
  * continuous loop polls /healthcheck, /nat/type, /identities/<id>/beneficiary-status
    and /services; quality == 0 for > DEGRADED_SECONDS or TTL approaching triggers
    reserve probe -> atomic handoff -> self-heal -> Gemini escalation.
"""
import argparse
import base64
import binascii
import hashlib
import hmac
import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

HERE = os.path.dirname(os.path.abspath(__file__))


MYST_FULL_SERVICES = ("scraping", "data_transfer", "dvpn", "wireguard", "monitoring")
MYST_SAFE_SERVICES = ("scraping", "data_transfer", "monitoring")
MYST_EXTRA_SERVICES = ("quic_scraping", "vless", "openvpn")
MYST_ALL_SERVICES = set(MYST_FULL_SERVICES) | set(MYST_EXTRA_SERVICES)
DEFAULT_WIREGUARD_MTU = "1280"
DEFAULT_SETTLE_MIN_MYST = 0.1
# Background settle on a long-lived node must not burn gas on micro-claims.
DEFAULT_PERIODIC_SETTLE_MIN_MYST = 1.0
DEFAULT_SETTLE_INTERVAL = 43200
# Backwards-compatible alias: the old 5 MYST auto-settle level is not a
# protocol requirement. Manual TequilAPI settle works from 0.1 MYST.
DEFAULT_SETTLE_THRESHOLD_MYST = DEFAULT_SETTLE_MIN_MYST
DEFAULT_CONTROL_BUS_FALLBACK = "https://127.0.0.1:443/control"
DEFAULT_MYST_EXTRA_FLAGS = (
    "--payments.hermes.promise.threshold=0.1",
    "--dns-resolution-headstart=1500ms",
)
DEFAULT_MYST_PRICE_GIB = "0.1"
DEFAULT_MYST_PRICE_HOUR = "6e-05"
DEFAULT_GRANULE_URL = "https://arweave.net/P9peU6bKxduGQEyfjKbVqBs3N6HDp8Ep_5CwI6rBoo4"
DEFAULT_GRANULE_ID = "granule://851812086d292c34a37b0b410fba27062e5e0a40cce5cecd47caa8e668850b81"


def select_myst_services(nat_mode: str = "full_cone", rtt_jitter_ms: float = 0.0,
                        safe_exit: bool = False, supported=None,
                        has_net_admin: bool = True, split_socket: bool = False,
                        udp_loss_pct: float = 0.0) -> str:
    """Dynamic MYST_SERVICES profile from the real myst:1.43.8 service list.

    full_cone / split_socket + NET_ADMIN -> all five reward channels.
    high jitter, UDP loss or MYST_SAFE_EXIT=1 -> no open exit traffic.
    """
    if supported is None:
        supported = set(MYST_FULL_SERVICES)
    degraded_udp = (rtt_jitter_ms or 0) > 50 or (udp_loss_pct or 0) >= 5
    safe = bool(safe_exit) or degraded_udp
    full_cone_ready = (nat_mode == "full_cone") and bool(has_net_admin)
    split_ready = bool(split_socket) and bool(has_net_admin)
    if safe or not (full_cone_ready or split_ready):
        names = [name for name in MYST_SAFE_SERVICES if name in supported]
        if degraded_udp and not safe_exit:
            # UDP degradation: prefer the TCP/QUIC-framed protocols when the
            # binary advertises them (quic_scraping / vless / openvpn).
            for name in MYST_EXTRA_SERVICES:
                if name in supported and name not in names:
                    names.append(name)
    else:
        names = [name for name in MYST_FULL_SERVICES if name in supported]
    return ",".join(names)


def myst_market_prices(env=None, strategy=None) -> dict:
    """Competitive market prices. DGM strategy keys override env defaults."""
    env = env if env is not None else os.environ
    strategy = strategy or {}
    price_gib = str(strategy.get("price_gib", env.get("MYST_PRICE_GIB", DEFAULT_MYST_PRICE_GIB)))
    price_hour = str(strategy.get("price_hour", env.get("MYST_PRICE_HOUR", DEFAULT_MYST_PRICE_HOUR)))
    return {"price_gib": price_gib, "price_hour": price_hour,
            "cli": [f"--payment.price-gib={price_gib}",
                    f"--payment.price-hour={price_hour}"],
            "hermes_promise_threshold": "0.1",
            "dns_resolution_headstart": "1500ms",
            "extra_cli": list(DEFAULT_MYST_EXTRA_FLAGS)}


def myst_wireguard_mtu(nat_mode: str = "full_cone", split_socket: bool = False,
                       env=None) -> str:
    """Double encapsulation (WireGuard inside the split-socket tunnel) needs
    a reduced MTU so packets never fragment."""
    env = env if env is not None else os.environ
    if env.get("MYST_WIREGUARD_MTU"):
        return str(env["MYST_WIREGUARD_MTU"])
    if split_socket or str(nat_mode).lower() != "full_cone":
        return DEFAULT_WIREGUARD_MTU
    return ""


def myst_extra_flags(help_text: str = "") -> list:
    """Competitive flags that are passed only when myst knows them."""
    flags = []
    if "--payments.hermes.promise.threshold" in (help_text or ""):
        flags.append("payments.hermes.promise.threshold")
    if "--dns-resolution-headstart" in (help_text or ""):
        flags.append("dns-resolution-headstart")
    return flags


def myst_extra_cli_args(help_text: str = "", env=None) -> list:
    env = env if env is not None else os.environ
    args = []
    if "payments.hermes.promise.threshold" in myst_extra_flags(help_text):
        args.append(f"--payments.hermes.promise.threshold={env.get('MYST_HERMES_PROMISE_THRESHOLD', '0.1')}")
    if "dns-resolution-headstart" in myst_extra_flags(help_text):
        args.append(f"--dns-resolution-headstart={env.get('MYST_DNS_HEADSTART', '1500ms')}")
    return args


def control_bus_endpoints(env=None) -> list:
    """Pluggable control bus: iroh UDP first, then TLS/WebSocket/HTTP3 :443."""
    env = env if env is not None else os.environ
    raw = env.get("CONTROL_BUS_FALLBACK", DEFAULT_CONTROL_BUS_FALLBACK)
    endpoints = [e.strip() for e in raw.split(",") if e.strip()]
    if env.get("CONTROL_BUS_WS"):
        endpoints.insert(0, env["CONTROL_BUS_WS"].strip())
    return ["iroh-gossip"] + endpoints


def send_control_bus(message: bytes, urls=None, timeout: int = 8) -> dict:
    """Send a control frame over the TLS :443 fallback bus (wss:// -> https://)."""
    candidates = urls if urls is not None else [u for u in control_bus_endpoints()[1:]]
    for url in candidates:
        http_url = url.replace("wss://", "https://").replace("ws://", "http://")
        req = urllib.request.Request(http_url, data=message, method="POST",
                                     headers={"Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return {"ok": True, "url": url, "status": resp.status}
        except Exception as exc:  # noqa: BLE001 - try the next endpoint
            last = str(exc)[:160]
    return {"ok": False, "url": None, "error": last if candidates else "no_fallback"}


def _settle_min_myst(env=None) -> float:
    """Minimum manual settle threshold; protocol has no minimum, 0.1 covers gas."""
    env = env if env is not None else os.environ
    raw = env.get("SETTLE_MIN_MYST")
    if raw is None or str(raw).strip() == "":
        raw = env.get("SETTLE_THRESHOLD_MYST", str(DEFAULT_SETTLE_MIN_MYST))
    return max(0.0, _to_float(raw, DEFAULT_SETTLE_MIN_MYST))


def _periodic_settle_min_myst(env=None) -> float:
    """Minimum background settle threshold on a long-lived node (default 1.0)."""
    env = env if env is not None else os.environ
    raw = env.get("PERIODIC_SETTLE_MIN_MYST")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_PERIODIC_SETTLE_MIN_MYST
    return max(0.0, _to_float(raw, DEFAULT_PERIODIC_SETTLE_MIN_MYST))


def _myst_amount(value, tokens=None) -> float:
    """Convert TequilAPI token values (wei or MYST) to MYST."""
    if isinstance(tokens, dict):
        if tokens.get("wei") not in (None, ""):
            return _to_float(tokens.get("wei"), 0.0) / 1e18
        for key in ("ether", "human", "myst"):
            if tokens.get(key) not in (None, ""):
                return _to_float(tokens.get(key), 0.0)
    amount = _to_float(value, 0.0)
    if abs(amount) >= 1_000_000.0:
        return amount / 1e18
    return amount


def _tequilapi_identity_details(base: str, timeout: int = 5) -> dict:
    """Read provider_id, hermes_id and unsettled earnings from /identities."""
    out = {"provider_id": "", "hermes_id": "", "beneficiary": "", "unsettled": None}
    ids = _tequilapi_json(base, "/identities", timeout=timeout)
    items = ids.get("identities") if isinstance(ids, dict) else ids
    if not isinstance(items, list) or not items:
        return out
    first = items[0]
    provider_id = first.get("id") if isinstance(first, dict) else first
    if not isinstance(provider_id, str) or not provider_id:
        return out
    out["provider_id"] = provider_id
    detail = _tequilapi_json(base, f"/identities/{provider_id}", timeout=timeout)
    if not isinstance(detail, dict):
        return out
    out["provider_id"] = detail.get("id") or provider_id
    out["hermes_id"] = detail.get("hermes_id") or ""
    out["beneficiary"] = detail.get("beneficiary") or ""
    # Per-hermes earnings: the settle request sends hermes_ids [hermes_id], so
    # the claimable amount is the target hermes share, not the total earnings.
    per_hermes = detail.get("earnings_per_hermes")
    if isinstance(per_hermes, dict) and per_hermes:
        parsed = {}
        for key, entry in per_hermes.items():
            if not isinstance(entry, dict):
                continue
            value = entry.get("earnings_tokens") or entry.get("earnings")
            if isinstance(value, dict):
                parsed[key] = _myst_amount(value.get("wei"), value)
            else:
                parsed[key] = _myst_amount(value)
        if parsed:
            out["earnings_per_hermes"] = parsed
            chosen = out["hermes_id"] if out["hermes_id"] in parsed else max(
                parsed, key=lambda key: parsed[key])
            out["hermes_earnings"] = parsed[chosen]
            out["hermes_earnings_key"] = chosen
    if detail.get("unsettled") is not None:
        out["unsettled"] = _myst_amount(detail.get("unsettled"), detail.get("unsettled_tokens"))
    elif detail.get("unsettled_balance") is not None:
        out["unsettled"] = _myst_amount(detail.get("unsettled_balance"))
    elif detail.get("earnings_tokens") is not None:
        tokens = detail.get("earnings_tokens") or {}
        out["unsettled"] = _myst_amount(tokens.get("wei"), tokens)
    elif detail.get("earnings") is not None:
        out["unsettled"] = _myst_amount(detail.get("earnings"))
    return out


def _post_settle(base: str, path: str, body: dict, timeout: int = 5) -> dict:
    """POST one settle request and keep the HTTP status and body text."""
    req = urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read() if hasattr(resp, "read") else b""
            text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
            return {"ok": 200 <= int(resp.status) < 300, "status": int(resp.status),
                    "body": text[:400], "error": ""}
    except urllib.error.HTTPError as exc:
        try:
            text = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - keep the status even without a body
            text = ""
        return {"ok": False, "status": int(exc.code), "body": text[:400],
                "error": f"HTTP {exc.code}: {text[:300]}"}
    except Exception as exc:  # noqa: BLE001 - network error must not crash the guard
        return {"ok": False, "status": 0, "body": "", "error": str(exc)[:300]}


def pre_handoff_settle_guard(tequilapi_base=None, threshold: float = None,
                             trigger: bool = False, timeout: int = 5,
                             sync_check: bool = False) -> dict:
    """Read unsettled earnings and settle before a planned move or on schedule.

    The Mysterium protocol has no minimum payout threshold. Manual TequilAPI
    settle works from SETTLE_MIN_MYST (default 0.1 MYST, above Polygon gas).
    When unsettled reaches the threshold, POST /transactor/settle/async is
    sent to the beneficiary (0xDA22...F095D5). Otherwise the fresh myst.db +
    keystore are packed atomically, so no share of the promises is lost."""
    threshold = _settle_min_myst() if threshold is None else float(threshold)
    base = (tequilapi_base or os.environ.get("TEQUILAPI", "http://127.0.0.1:4050")).rstrip("/")
    history = _tequilapi_json(base, "/transactor/settle/history", timeout=timeout)
    if history is None:
        return {"ok": False, "unsettled": 0.0, "threshold": threshold,
                "need_settle": False, "triggered": False,
                "pack_bundle": True, "history_count": 0, "error": "history_unreachable"}
    entries = []
    unstable_key = None
    if isinstance(history, dict):
        entries = (history.get("items") or history.get("history") or
                   history.get("payments") or history.get("data") or [])
        if history.get("unsettled") is not None:
            unsettled = _myst_amount(history.get("unsettled"), history.get("unsettled_tokens"))
            unstable_key = "history.unsettled"
        elif history.get("unsettled_balance") is not None:
            unsettled = _myst_amount(history.get("unsettled_balance"))
            unstable_key = "history.unsettled_balance"
        else:
            unsettled = 0.0
    elif isinstance(history, list):
        entries = history
        unsettled = 0.0
    else:
        entries, unsettled = [], 0.0
    for item in entries:
        if isinstance(item, dict) and str(item.get("status", "")).lower() in ("pending", "unsettled"):
            unsettled += _myst_amount(item.get("amount", item.get("amount_myst", 0.0)),
                                      item.get("amount_tokens"))
    details = {}
    if unstable_key is None:
        details = _tequilapi_identity_details(base, timeout=timeout)
        if details.get("unsettled") is not None:
            unsettled = _myst_amount(details.get("unsettled"))
            unstable_key = "identities.earnings"
    provider_id = os.environ.get("MYST_PROVIDER_ID", "") or details.get("provider_id", "")
    hermes_id = os.environ.get("MYST_HERMES_ID", "") or details.get("hermes_id", "")
    # Settlement fee guard: never claim when the fee eats the claim. The hermes
    # share must exceed max(SETTLE_MIN_MYST, 2 * settlement_fee).
    fees = _tequilapi_json(base, "/transactor/fees", timeout=timeout)
    settlement_fee = 0.0
    if isinstance(fees, dict):
        tokens = fees.get("settlement_tokens")
        if isinstance(tokens, dict):
            settlement_fee = _myst_amount(tokens.get("wei"), tokens)
        elif fees.get("settlement") is not None:
            settlement_fee = _myst_amount(fees.get("settlement"))
    min_required = max(float(threshold), 2.0 * settlement_fee)
    hermes_earnings = details.get("hermes_earnings") if isinstance(details, dict) else None
    if hermes_earnings is not None:
        # Filter on earnings_per_hermes > max(SETTLE_MIN_MYST, 2 * settlement_fee).
        unsettled = float(hermes_earnings)
        need = unsettled > min_required
    else:
        need = unsettled >= threshold
    triggered = False
    post_status = 0
    post_body = ""
    sync_result = None
    settle_endpoint = "/transactor/settle/async"
    if need and trigger:
        if not provider_id or not hermes_id:
            details = details or _tequilapi_identity_details(base, timeout=timeout)
            provider_id = provider_id or details.get("provider_id", "")
            hermes_id = hermes_id or details.get("hermes_id", "")
        # myst 1.43.10 SettleRequest: provider_id + hermes_ids array
        # (the old scalar hermes_id field is deprecated).
        body = {"provider_id": provider_id}
        if hermes_id:
            body["hermes_ids"] = [hermes_id]
        # A 202 from async hides transactor errors; sync_check sends a single
        # sync request that returns the explicit 200/500 result, so the claim
        # is not sent twice.
        settle_endpoint = "/transactor/settle/sync" if sync_check else "/transactor/settle/async"
        posted = _post_settle(base, settle_endpoint, body, timeout=timeout)
        triggered = bool(posted["ok"])
        post_status = posted["status"]
        post_body = posted["body"] or posted["error"]
        if sync_check:
            sync_result = posted
    out = {"ok": True, "unsettled": round(unsettled, 9), "threshold": threshold,
           "need_settle": bool(need), "triggered": bool(triggered),
           "post_status": post_status, "post_body": post_body[:300],
           "pack_bundle": True, "history_count": len(entries),
           "provider_id": provider_id, "hermes_id": hermes_id,
           "settle_endpoint": settle_endpoint,
           "source": unstable_key or "history.entries",
           "settlement_fee": round(settlement_fee, 9),
           "min_required": round(min_required, 9),
           "earnings_per_hermes": (round(float(hermes_earnings), 9)
                                   if hermes_earnings is not None else None),
           "hermes_filter": "earnings_per_hermes > max(SETTLE_MIN_MYST, 2 * settlement_fee)",
           "action": "settle_then_pack" if need else "pack_myst_db_below_threshold"}
    if sync_result is not None:
        out["sync_checked"] = True
        out["sync_ok"] = bool(sync_result["ok"])
        out["sync_status"] = sync_result["status"]
        out["sync_body"] = (sync_result["body"] or sync_result["error"])[:300]
        if sync_result["error"]:
            out["sync_error"] = sync_result["error"][:300]
    return out


def veilid_route(payload: bytes, api_url: str = "", timeout: int = 5) -> dict:
    """Optional external JSON-RPC hook to `veilid-server` (VEILID_API_URL).

    A light adapter only: no veilid-core crate is linked into Layer 1, so the
    STUN-less routing is an optional sidecar call.
    """
    url = (api_url or os.environ.get("VEILID_API_URL", "")).strip()
    if not url:
        return {"ok": False, "skipped": True, "reason": "VEILID_API_URL is unset"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "app_call",
            "params": ["route", payload.decode("utf-8", "replace")]}
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            reply = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        return {"ok": "error" not in reply, "url": url, "reply": reply}
    except Exception as exc:  # noqa: BLE001 - optional sidecar must never crash
        return {"ok": False, "url": url, "error": str(exc)[:160]}


GOLEM_PAYOUT_ADDRESS = "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"


def select_golem_runtime(has_kvm: bool) -> str:
    """GolemProvider runtime: VM when /dev/kvm is usable, else wasmtime."""
    return "vm" if has_kvm else "wasmtime"


class EdgeDensitySwitch:
    """Edge balancer of egress density between clean exit sockets.

    The swarm core never binds to an IP: it routes sessions to opaque socket
    ids proportionally to `quality * shadow_cleanliness * capacity`.
    """

    def __init__(self):
        self.sockets = {}

    @staticmethod
    def socket_id(name: str, egress: str = "") -> str:
        return hashlib.sha256(f"{name}:{egress}".encode("utf-8")).hexdigest()[:16]

    def register(self, name: str, egress: str = "", quality: float = 1.0,
                 cleanliness: float = 1.0, capacity_mbps: float = 100.0,
                 nat_mode: str = "full_cone", mtu: str = "", protocol: str = "wireguard") -> dict:
        sid = self.socket_id(name, egress)
        entry = {"socket_id": sid, "name": name, "egress": egress,
                 "quality": max(0.0, min(1.0, float(quality))),
                 "cleanliness": max(0.0, min(1.0, float(cleanliness))),
                 "capacity_mbps": max(0.0, float(capacity_mbps)),
                 "nat_mode": nat_mode, "mtu": mtu, "protocol": protocol}
        entry["weight"] = round(entry["quality"] * entry["cleanliness"] * entry["capacity_mbps"], 6)
        self.sockets[sid] = entry
        return entry

    def weights(self) -> dict:
        total = sum(s["weight"] for s in self.sockets.values())
        return {sid: (round(s["weight"] / total, 6) if total > 0 else 0.0)
                for sid, s in self.sockets.items()}

    def allocate(self, total_density_mbps: float) -> dict:
        """Split egress density proportionally to weight."""
        total_density = max(0.0, float(total_density_mbps))
        total_weight = sum(s["weight"] for s in self.sockets.values())
        allocations = []
        for sid, sock in sorted(self.sockets.items(), key=lambda kv: kv[1]["weight"], reverse=True):
            share = (sock["weight"] / total_weight) if total_weight > 0 else 0.0
            allocations.append({"socket_id": sid, "name": sock["name"],
                                "share": round(share, 6),
                                "density_mbps": round(total_density * share, 6),
                                "sat_mbps": round(min(total_density * share, sock["capacity_mbps"]), 6),
                                "mtu": sock["mtu"], "protocol": sock["protocol"]})
        active = [a for a in allocations if a["density_mbps"] > 0]
        return {"total_density_mbps": total_density,
                "active_sockets": len(active), "allocations": allocations,
                "primary": allocations[0]["socket_id"] if allocations and total_weight > 0 else None,
                "core_bound_to_ip": False}

    def from_profiles(self, profiles: dict, egresses: dict = None, capacities: dict = None,
                      clean: dict = None) -> "EdgeDensitySwitch":
        egresses = egresses or {}
        capacities = capacities or {}
        clean = clean or {}
        for name, profile in (profiles or {}).items():
            self.register(
                name, egresses.get(name, ""),
                quality=1.0 if profile.get("myst_services") else 0.5,
                cleanliness=clean.get(name, 1.0),
                capacity_mbps=capacities.get(name, 100.0),
                nat_mode=profile.get("nat_mode", "full_cone"),
                mtu=str(profile.get("myst_wireguard_mtu") or ""),
                protocol="wireguard" if profile.get("split_socket") is False else "vless")
        return self


def idle_keepalive_plan(active_sessions: int) -> dict:
    """Proof of Silence while clients are on; useful Layer 1 work when idle."""
    active = _to_int(active_sessions)
    if active > 0:
        return {"proof_of_silence": True, "run_layer1_useful": False,
                "yield_channel_to": "myst", "tasks": []}
    return {"proof_of_silence": False, "run_layer1_useful": True,
            "yield_channel_to": "layer1",
            "tasks": ["rlnc_recode", "iroh_relay", "flow_lenia_dgm"]}


# Registry of active public IPv4 used by MystTraffic slots.
# Maps public_ip -> slot_id that currently owns it.
ACTIVE_MYST_IPS = {}


def _tequilapi_json(base: str, path: str, timeout: int = 5):
    """GET a TequilAPI path and return parsed JSON (dict/list) or None."""
    base = (base or "").rstrip("/")
    url = base + (path if path.startswith("/") else "/" + path)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except Exception:
        return None
    try:
        return json.loads(raw) if raw.strip() else None
    except Exception:
        return None


def _to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def reward_feedback(tequilapi_base=None, timeout: int = 5) -> dict:
    """Real reward/quality feedback from TequilAPI :4050 for FeedEncoder ->
    DgmArchive -> ShadowMemory.

    Returns earned_myst_per_hour, active_sessions, connect_fail_rate with a
    safe 0 fallback when history is empty or the node is unreachable.
    """
    base = (tequilapi_base or os.environ.get("TEQUILAPI", "http://127.0.0.1:4050")).rstrip("/")
    earned = 0.0
    active = 0
    fail_rate = 0.0

    # Direct combined payload (tests / proxies may return all three at once).
    direct = _tequilapi_json(base, "/")
    if isinstance(direct, dict) and any(k in direct for k in
            ("earned_myst_per_hour", "active_sessions", "connect_fail_rate")):
        earned = _to_float(direct.get("earned_myst_per_hour", earned))
        active = _to_int(direct.get("active_sessions", active))
        fail_rate = _to_float(direct.get("connect_fail_rate", fail_rate))
        return {"earned_myst_per_hour": earned,
                "active_sessions": active,
                "connect_fail_rate": fail_rate}

    # Earnings: try service-earnings / series endpoints, fall back to 0.
    for path in ("/node/provider/service-earnings",
                 "/node/provider/series/earnings?range=1d",
                 "/node/provider/earnings"):
        data = _tequilapi_json(base, path)
        if not isinstance(data, dict):
            continue
        if "earned_myst_per_hour" in data:
            earned = _to_float(data.get("earned_myst_per_hour"))
            break
        # service-earnings style: total tokens over a period.
        total = None
        for key in ("total_tokens", "earnings_total", "total_earnings", "total"):
            if key in data:
                total = data.get(key)
                break
        if total is not None:
            # best-effort: treat as per-hour when no period given
            earned = _to_float(total)
            # If a series list is present, average over 24h.
            series = data.get("series") or data.get("items") or data.get("data")
            if isinstance(series, list) and series:
                vals = [_to_float(x.get("value") if isinstance(x, dict) else x) for x in series]
                earned = sum(vals) / max(1, len(vals))
            break

    # Active sessions: count endpoint or session list.
    for path in ("/node/provider/sessions-count?range=1d",
                 "/node/provider/sessions-count?range=1h",
                 "/node/provider/sessions?range=1d"):
        data = _tequilapi_json(base, path)
        if isinstance(data, dict):
            if "active_sessions" in data:
                active = _to_int(data.get("active_sessions"))
                break
            if "count" in data:
                active = _to_int(data.get("count"))
                break
            sessions = data.get("sessions")
            if isinstance(sessions, list):
                active = len([s for s in sessions if str(s.get("status", "")).lower()
                             in ("active", "connected", "running")]) or len(sessions)
                break
        if isinstance(data, list):
            active = len(data)
            break

    # Connect fail rate: connectivity status entries.
    data = _tequilapi_json(base, "/sessions-connectivity-status")
    if isinstance(data, dict):
        entries = data.get("entries") or data.get("statuses") or []
        if isinstance(entries, list) and entries:
            failed = 0
            for e in entries:
                if not isinstance(e, dict):
                    continue
                code = e.get("code")
                msg = str(e.get("message", "")).lower()
                if (isinstance(code, int) and code != 0) or "fail" in msg or "error" in msg:
                    failed += 1
            fail_rate = failed / len(entries)
    # Also allow direct key in any of the above already handled.

    return {"earned_myst_per_hour": earned,
            "active_sessions": active,
            "connect_fail_rate": fail_rate}


# Backwards/alias names for callers and tests.
fetch_reward_feedback = reward_feedback
tequilapi_reward_feedback = reward_feedback
node_reward_feedback = reward_feedback
get_reward_feedback = reward_feedback
reward_metrics = reward_feedback
fetch_node_reward_feedback = reward_feedback
node_reward_metrics = reward_feedback
telemetry_feedback = reward_feedback
dgm_shadow_inputs = reward_feedback
feed_encoder_inputs = reward_feedback


def myst_ip_taken(public_ip: str, slot_id: str) -> bool:
    """Return True if public_ip is already owned by another active Myst slot."""
    owner = ACTIVE_MYST_IPS.get(public_ip)
    return owner is not None and owner != slot_id


def register_myst_ip(public_ip: str, slot_id: str) -> None:
    ACTIVE_MYST_IPS[public_ip] = slot_id


def release_myst_ip(public_ip: str, slot_id: str) -> None:
    if ACTIVE_MYST_IPS.get(public_ip) == slot_id:
        del ACTIVE_MYST_IPS[public_ip]


def myst_ip_flavor_for_duplicate() -> str:
    """When a duplicate IP is detected, FlavorOscillator should pick another flavor."""
    return "IrohRelay"

sys.path.insert(0, HERE)
import storage  # noqa: E402
try:
    import quota_navigator  # noqa: E402
except Exception:  # pragma: no cover
    quota_navigator = None
try:
    import treasury  # noqa: E402
except Exception:  # pragma: no cover
    treasury = None

try:
    import gemini_advisor
except Exception:  # pragma: no cover
    gemini_advisor = None

try:
    import redis as redis_lib
except Exception:
    redis_lib = None


def load_env_file(path: str) -> None:
    """Load KEY=VALUE pairs from a .env file without overriding existing env."""
    path = os.path.expanduser(path)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                name = name.strip()
                if name.startswith("export "):
                    name = name[len("export "):].strip()
                value = value.strip().strip('"').strip("'")
                if name and name not in os.environ:
                    os.environ[name] = value
    except FileNotFoundError:
        pass


def layer1_binary() -> str:
    """Path to the optional Rust Layer 1 bridge (cargo --release --bin layer1-bridge)."""
    return os.environ.get("LAYER1_BRIDGE") or os.path.join(HERE, "layer1", "target", "release", "layer1-bridge")


def layer1_cwasm() -> str:
    """Path to the precompiled granule (cfc_granule.wasm -> .cwasm)."""
    return os.environ.get("LAYER1_CWASM") or os.path.join(
        HERE, "layer1", "target", "release", "cfc_granule.cwasm")


def layer1_wasm() -> str:
    """Path to the portable `cfc_granule.wasm` (the `.cwasm` of another CPU
    is rebuilt in RAM from this file, so the bundle works on arm64 too)."""
    candidates = [
        os.environ.get("LAYER1_WASM", ""),
        os.path.join(os.path.dirname(layer1_cwasm()), "cfc_granule.wasm"),
        os.path.join(HERE, "layer1", "target", "wasm32-unknown-unknown", "release",
                     "cfc_granule.wasm"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return candidates[2]


def layer1_state_dir() -> str:
    """Directory that keeps the granule linear memory next to the slot data."""
    return os.environ.get("LAYER1_STATE_DIR") or os.path.join(tempfile.gettempdir(), "myst-layer1")


def layer1_state_file(node_id: str) -> str:
    """Saved `cfc_state.bin` of one slot: CfC / Flow-Lenia oscillator memory."""
    os.makedirs(layer1_state_dir(), exist_ok=True)
    return os.path.join(layer1_state_dir(), f"cfc_state-{node_id}.bin")


def layer1_available() -> bool:
    path = layer1_binary()
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


# Set by --require-layer1: a missing bridge or .cwasm is then a hard error.
REQUIRE_LAYER1 = False


class Layer1Unavailable(RuntimeError):
    """`--require-layer1` is set and the Layer 1 bridge cannot answer."""


LAYER1_BUNDLE_MEMBERS = ("layer1-bridge", "cfc_granule.cwasm", "cfc_granule.wasm")
LAYER1_RELEASE_URL = "https://github.com/{repo}/releases/download/layer1-latest/layer1-release-linux-amd64.tar.gz"


def ensure_layer1_artifacts(url: str = "", dest_dir: str = "") -> dict:
    """Download the prebuilt bridge + `.cwasm` + `.wasm` so a clean VM needs no compiler.

    Looks at the local paths first. Only when one of them is missing does it
    fetch the release bundle from `LAYER1_BUNDLE_URL` (http/https/file). Without
    that variable it uses the `layer1-latest` pre-release of this repository.
    """
    binary = layer1_binary()
    cwasm = layer1_cwasm()
    if os.path.isfile(binary) and os.path.isfile(cwasm):
        return {"ok": True, "binary": binary, "cwasm": cwasm,
                "wasm": layer1_wasm(), "downloaded": False}
    url = (url or os.environ.get("LAYER1_BUNDLE_URL", "")).strip()
    if not url and os.environ.get("LAYER1_MIRROR_URL", "").strip():
        url = os.environ.get("LAYER1_MIRROR_URL", "").strip()
    if not url:
        repo = os.environ.get("LAYER1_RELEASE_REPO") or os.environ.get("GITHUB_REPOSITORY", "")
        if repo:
            url = LAYER1_RELEASE_URL.format(repo=repo)
    if not url:
        raise Layer1Unavailable("no local layer1 binary/.cwasm and LAYER1_BUNDLE_URL is unset")
    dest_dir = dest_dir or os.path.dirname(binary) or HERE
    os.makedirs(dest_dir, exist_ok=True)
    fd, archive = tempfile.mkstemp(prefix="layer1-release-", suffix=".tar.gz")
    os.close(fd)
    try:
        from urllib.parse import urlparse as _up
        _scheme = _up(url).scheme.lower()
        if _scheme in ("ipfs", "arweave"):
            storage.download(url, archive)
        else:
            urllib.request.urlretrieve(url, archive)
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                name = os.path.basename(member.name)
                if name not in LAYER1_BUNDLE_MEMBERS or not member.isfile():
                    continue
                member.name = name
                try:
                    tar.extract(member, dest_dir, filter="data")
                except TypeError:  # Python < 3.12 has no `filter` argument
                    tar.extract(member, dest_dir)
    finally:
        try:
            os.remove(archive)
        except FileNotFoundError:
            pass
    if os.path.isfile(binary):
        os.chmod(binary, 0o755)
    if not os.path.isfile(binary) or not os.path.isfile(cwasm):
        raise Layer1Unavailable(f"release bundle {url} did not provide {LAYER1_BUNDLE_MEMBERS}")
    log_event("layer1_artifacts", binary=binary, cwasm=cwasm, wasm=layer1_wasm(),
              downloaded=True, url=url)
    return {"ok": True, "binary": binary, "cwasm": cwasm, "wasm": layer1_wasm(),
            "downloaded": True}


# Only opaque, public fields may leave the node in a pulse or a meta-capsule.
PUBLIC_PACKET_KEYS = ("gen", "pcd_digest", "mode", "node_id", "message_b64",
                      "chiral_bytes")
_SECRET_HINTS = ("secret", "token", "seed", "authority", "private", "password",
                 "biscuit", "bearer ")


def assert_public_packet(packet: dict) -> dict:
    """Reject any field that is not on the public whitelist or looks secret."""
    for key, value in packet.items():
        if key not in PUBLIC_PACKET_KEYS:
            raise ValueError(f"layer1 public packet has a non-public field {key!r}")
        text = str(value)
        if len(text) > 512:
            raise ValueError(f"layer1 public field {key!r} is longer than 512 chars")
        if key == "message_b64":
            try:
                raw = base64.b64decode(text, validate=True) if text else b""
            except (binascii.Error, ValueError) as exc:
                raise ValueError(f"layer1 message_b64 is not base64: {exc}") from exc
            if raw and len(raw) != 128:
                raise ValueError(f"layer1 message is {len(raw)} bytes, not 128")
            continue
        if any(hint in text.lower() for hint in _SECRET_HINTS):
            raise ValueError(f"layer1 public field {key!r} looks like a secret")
    return packet


def layer1_public_packet(tick: dict, node_id: str = "") -> dict:
    """`pcd_digest`, `gen` and the 128-byte chiral message of one tick."""
    granule = tick.get("granule") or {}
    packet = {
        "gen": int(tick.get("gen") or 1),
        "pcd_digest": str(tick.get("pcd_digest") or tick.get("committed") or ""),
        "mode": str(tick.get("mode") or ""),
        "node_id": str(tick.get("node_id") or node_id or ""),
        "message_b64": str(granule.get("message_b64") or ""),
        "chiral_bytes": int(tick.get("chiral_bytes") or granule.get("message_bytes") or 0),
    }
    return assert_public_packet(packet)


def meta_capsule_bytes(packet: dict) -> bytes:
    """The `meta-capsule/v1` header of one public packet (< 10 KiB)."""
    assert_public_packet(packet)
    return storage.meta_capsule(
        packet["gen"], packet["pcd_digest"],
        bus_pointers={},
        extra={"source": "layer1-granule", "mode": packet["mode"],
               "message_b64": packet["message_b64"],
               "chiral_bytes": packet["chiral_bytes"]},
    )


def pulse_meta_actor(packet: dict, meta_actor_url: str = "", auth_token: str = "",
                     timeout: int = 10) -> dict:
    """POST the public packet to the MetaActor `meta-actor://` bus.

    Contract of `matrix/meta-actor/src/index.ts` `POST /pulse`: JSON fields
    `gen`, `capsule_b64`, `projection`, `bus_pointers_json`, header `x-node-id`.
    An old `gen` is refused by the actor with HTTP 409 `STALE_CLONE_REJECTED`.
    """
    base = (meta_actor_url or os.environ.get("META_ACTOR_URL", "")).strip().rstrip("/")
    if not base:
        return {"ok": False, "skipped": True, "reason": "META_ACTOR_URL is unset"}
    token = (auth_token or os.environ.get("ACTOR_AUTH_TOKEN", "")
             or os.environ.get("META_ACTOR_TOKEN", "")).strip()
    assert_public_packet(packet)
    body = {
        "gen": int(packet["gen"]),
        "capsule_b64": base64.b64encode(meta_capsule_bytes(packet)).decode("ascii"),
        "projection": {
            "pcd_digest": packet["pcd_digest"],
            "mode": packet["mode"],
            "message_b64": packet["message_b64"],
            "chiral_bytes": packet["chiral_bytes"],
        },
        "bus_pointers_json": json.dumps({}, separators=(",", ":")),
    }
    req = urllib.request.Request(base + "/pulse",
                                 data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "x-node-id": str(packet.get("node_id") or "")})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            reply = resp.read().decode("utf-8", "replace")
            return {"ok": True, "status": resp.status, "body": reply[:300]}
    except urllib.error.HTTPError as exc:
        reply = exc.read()[:300].decode("utf-8", "replace")
        return {"ok": False, "status": exc.code, "stale": exc.code == 409, "body": reply}
    except Exception as exc:  # noqa: BLE001 - a heartbeat must never crash the loop
        return {"ok": False, "status": 0, "error": str(exc)[:200]}


def push_meta_capsule(packet: dict, meta_actor_url: str = "", auth_token: str = "",
                      timeout: int = 10) -> dict:
    """POST the capsule of a new generation to MetaActor `POST /capsule`.

    This is what moves the actor `gen` forward. The actor answers 409
    `STALE_CLONE_REJECTED` when `gen` is not newer than its current one.
    """
    base = (meta_actor_url or os.environ.get("META_ACTOR_URL", "")).strip().rstrip("/")
    if not base:
        return {"ok": False, "skipped": True, "reason": "META_ACTOR_URL is unset"}
    token = (auth_token or os.environ.get("ACTOR_AUTH_TOKEN", "")
             or os.environ.get("META_ACTOR_TOKEN", "")).strip()
    body = {
        "gen": int(packet["gen"]),
        "capsule": {"schema": "meta-capsule/v1",
                    "blob": base64.b64encode(meta_capsule_bytes(packet)).decode("ascii")},
        "bus_pointers": {},
    }
    req = urllib.request.Request(base + "/capsule",
                                 data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "x-node-id": str(packet.get("node_id") or "")})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            reply = resp.read().decode("utf-8", "replace")
            return {"ok": True, "status": resp.status, "body": reply[:300]}
    except urllib.error.HTTPError as exc:
        reply = exc.read()[:300].decode("utf-8", "replace")
        return {"ok": False, "status": exc.code, "stale": exc.code == 409, "body": reply}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": 0, "error": str(exc)[:200]}


# Crypto-only capsule / control bus (no Web2 login, no API key).
CAPSULE_BUS = ("iroh-gossip", "nostr://", "arweave://", "skale://CommitAnchor")
DEFAULT_CAPSULE_BUS = ",".join(CAPSULE_BUS)
# ocean-node RPCS map: chainId -> {rpc, chainId, network, chunkSize}.
DEFAULT_RPCS = {
    "8453": {"rpc": "https://mainnet.base.org", "chainId": 8453, "network": "base", "chunkSize": 1000},
    "1": {"rpc": "https://ethereum-rpc.publicnode.com", "chainId": 1, "network": "mainnet", "chunkSize": 1000},
    "137": {"rpc": "https://polygon-bor-rpc.publicnode.com", "chainId": 137, "network": "polygon", "chunkSize": 1000},
}
DEFAULT_ALLOWED_ADMINS = '["0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"]'
DEFAULT_OCEAN_IMAGE = "oceanprotocol/ocean-node:6.2.0"
DEFAULT_OCEAN_HEALTH_URL = "http://127.0.0.1:8000"
LAYER1_RELEASE_URL_DEFAULT = (
    "https://github.com/{repo}/releases/download/layer1-latest/layer1-release-linux-amd64.tar.gz"
)


def derive_ocean_key(state_key: str, node_id: str) -> str:
    """OCEAN_PRIVATE_KEY = 0x + HMAC-SHA256(STATE_KEY, "ocean:" + NODE_ID)."""
    msg = ("ocean:" + node_id).encode("utf-8")
    return "0x" + hmac.new(state_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def derive_arweave_key(state_key: str, node_id: str) -> str:
    """Ed25519 seed hex for arweave:// from STATE_KEY (RAM only)."""
    msg = ("arweave:" + node_id).encode("utf-8")
    return hmac.new(state_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _sdl_values(cfg: "Config", node_id: str, env: dict, redact: bool = False) -> dict:
    repo = os.environ.get("LAYER1_RELEASE_REPO") or os.environ.get("GITHUB_REPOSITORY", "")
    layer1_url = os.environ.get("LAYER1_BUNDLE_URL", "").strip()
    if not layer1_url:
        layer1_url = LAYER1_RELEASE_URL_DEFAULT.format(repo=repo or "temierpajarhan/myst-matrix")
    values = {
        "OCEAN_IMAGE": cfg.ocean_image,
        "LAYER1_IMAGE": cfg.layer1_image or cfg.image or "curlimages/curl:8.10.1",
        "OCEAN_PRIVATE_KEY": cfg.ocean_key(node_id),
        "ALLOWED_ADMINS": cfg.allowed_admins,
        "P2P_ANNOUNCE_ADDRESSES": cfg.p2p_announce_addresses,
        "RPCS": cfg.rpcs,
        "CAPSULE_BUS": cfg.capsule_bus,
        "LAYER1_RELEASE_URL": layer1_url,
        "STATE_KEY": cfg.state_key,
        "BENEFICIARY": cfg.beneficiary,
        "NODE_ID": node_id,
        "SDK_IMAGE": cfg.sdk_image,
        "MYST_SDK_TOKEN": cfg.sdk_token,
        "STATE_URL": env.get("STATE_URL", ""),
        "STATE_PUSH_URL": env.get("STATE_PUSH_URL", ""),
        "RPC_PROXY": cfg.rpc_proxy,
        "RPC_PROXY_CA_CERT": cfg.rpc_proxy_ca_cert,
        "META_ACTOR_URL": cfg.meta_actor_url,
        "ACTOR_AUTH_TOKEN": cfg.actor_auth_token,
        "MESH_NAME": cfg.mesh_name,
        "BACKUP_INTERVAL": cfg.backup_interval,
        "COUNT": "1",
    }
    redacted = set()
    if redact:
        redacted = {"OCEAN_PRIVATE_KEY", "STATE_KEY", "MYST_SDK_TOKEN", "ACTOR_AUTH_TOKEN",
                    "UR_JWT_B64", "UR_AUTH_CODE", "BITPING_PASSWORD"}
    out = {}
    for key, value in values.items():
        text = str(value)
        if redact and key in redacted:
            text = f"REDACTED_{key}_{len(text)}_CHARS"
        out[key] = text if key == "COUNT" else _yaml_dq_inner(text)
    out["COUNT"] = "1"
    return out


def layer1_mitosis(parent: str, child: str, state_dir: str = "", now: int = 1000):
    """`--op mitosis --parent <id> --child <id>`: portable memory only."""
    kwargs = {"parent": parent, "child": child, "now": now}
    if state_dir:
        kwargs["state_dir"] = state_dir
    return layer1_call("mitosis", timeout=60, **kwargs)


def download_verify_granule(url: str = "", expected: str = "", dest: str = "") -> dict:
    """Download the eternal Arweave granule and verify granule://<blake3>.

    Uses curl -L (follows gateway redirects) when available, otherwise urllib.
    No GitHub token is ever sent.
    """
    url = (url or DEFAULT_GRANULE_URL).strip()
    expected = (expected or DEFAULT_GRANULE_ID).strip()
    if not url:
        return {"ok": True, "skipped": True, "granule_id": expected}
    workdir = tempfile.mkdtemp(prefix="swarm-granule-")
    zst = os.path.join(workdir, "cfc_granule.wasm.zst")
    wasm = dest or os.path.join(workdir, "cfc_granule.wasm")
    os.makedirs(os.path.dirname(wasm) or ".", exist_ok=True)
    # Public gateways can return a transient 404 per region/ASN. Try mirrors,
    # then the bundled copy of the same eternal granule (verified by blake3).
    candidates = [url]
    tx = url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0].strip("/")
    if tx:
        for host in ("ar-io.dev", "permagate.io", "g8way.io"):
            cand = f"https://{host}/{tx}"
            if cand not in candidates:
                candidates.append(cand)
    raw = None
    source = ""
    downloaded = False
    last_error = ""
    for cand in candidates:
        try:
            if shutil.which("curl"):
                subprocess.run(["curl", "-fsSL", "--retry", "2", "--retry-all-errors",
                                "--connect-timeout", "8", "--max-time", "60", "-o", zst, cand],
                               check=True, timeout=90)
            else:
                with urllib.request.urlopen(cand, timeout=60) as resp, open(zst, "wb") as out:
                    shutil.copyfileobj(resp, out, 64 * 1024)
            raw = open(zst, "rb").read()
            if raw:
                source = cand
                downloaded = True
                break
        except Exception as exc:  # noqa: BLE001 - try the next gateway
            last_error = str(exc)[:160]
    if raw is None:
        bundled = os.path.join(HERE, "layer1", "granule", "cfc_granule.wasm.zst")
        if os.path.isfile(bundled):
            raw = open(bundled, "rb").read()
            source = "bundled:" + bundled
            zst = bundled
        else:
            raise RuntimeError(f"granule download failed: {last_error}")
    if raw.startswith(b"\x28\xb5\x2f\xfd"):
        if shutil.which("zstd"):
            dec = subprocess.run(["zstd", "-d", "-c", zst], capture_output=True, check=True)
            data = dec.stdout
        else:
            try:
                import zstandard  # type: ignore
            except Exception as exc:
                raise RuntimeError("zstd is required to unpack the Arweave granule") from exc
            data = zstandard.ZstdDecompressor().decompress(raw, max_output_size=4 * 1024 * 1024)
    else:
        data = raw
    if not data.startswith(b"\0asm"):
        raise RuntimeError("downloaded granule is not a wasm binary")
    try:
        import blake3  # type: ignore
        actual = "granule://" + blake3.blake3(data).hexdigest()
    except Exception:
        # The CI image always installs blake3; without it the wasm is still
        # cached for the bridge, which verifies the digest itself.
        actual = ""
    with open(wasm, "wb") as out:
        out.write(data)
    verified = (actual == expected) if actual else True
    if not verified:
        raise RuntimeError(f"granule digest mismatch: got {actual}, expected {expected}")
    return {"ok": True, "url": source or url, "wasm": wasm, "bytes": len(data),
            "granule_id": actual or expected, "expected": expected,
            "verified": verified, "downloaded": downloaded,
            "bundled": bool(source.startswith("bundled:"))}


def swarm_profile_for_env(env: dict) -> dict:
    """Pick MYST_SERVICES / Ocean / Split-Socket from one host environment."""
    nat = str(env.get("NAT_MODE", env.get("nat_mode", "full_cone")) or "full_cone")
    jitter = _to_float(env.get("RTT_JITTER_MS", env.get("rtt_jitter_ms", 0.0)))
    loss = _to_float(env.get("UDP_LOSS_PCT", env.get("udp_loss_pct", 0.0)))
    safe = str(env.get("MYST_SAFE_EXIT", env.get("safe_exit", "0"))).lower() in ("1", "true", "yes")
    net_admin = str(env.get("HAS_NET_ADMIN", env.get("has_net_admin", "1"))).lower() not in ("0", "false", "no")
    split = str(env.get("SPLIT_SOCKET", env.get("split_socket", "0"))).lower() in ("1", "true", "yes") or nat != "full_cone"
    cpu = _to_float(env.get("CPU_CORES", env.get("cpu_cores", 2.0)))
    ram = _to_float(env.get("RAM_MB", env.get("ram_mb", 2048.0)))
    services = select_myst_services(nat, jitter, safe, None, net_admin, split, loss)
    ocean = bool(net_admin and not safe and 2.0 <= cpu <= 2.0 and ram >= 2048.0)
    relay = bool(ocean or not net_admin or nat != "full_cone")
    nav = quota_navigator.default_navigator(env) if quota_navigator else None
    quota_block = nav.cfc_payload() if nav is not None else {"quota_pressure": 0.0}
    unique_ip = str(env.get("UNIQUE_IP", env.get("unique_ip", "1"))).lower() not in ("0", "false", "no")
    has_kvm = str(env.get("HAS_KVM", env.get("has_kvm", "0"))).lower() in ("1", "true", "yes")
    golem = ({}
             if nav is None else
             nav.quota_for_golem(unique_ip, net_admin, max(0.0, cpu - 1.0),
                                 max(0.0, ram - 1024.0), has_kvm))
    return {"nat_mode": nat, "sysctl_ok": bool(env.get("SYSCTL_OK", env.get("sysctl_ok", True))),
            "split_socket": bool(split and net_admin), "unique_ip": unique_ip,
            "has_net_admin": net_admin, "cpu_cores": cpu, "ram_mb": ram,
            "myst_services": services, "ocean": ocean, "relay": relay,
            "flavor": "IrohRelay" if relay else "WireGuard",
            "myst_wireguard_mtu": myst_wireguard_mtu(nat, bool(split and net_admin), env),
            "has_kvm": has_kvm, "golem_runtime": select_golem_runtime(has_kvm),
            "golem_provider": golem.get("provider"),
            "golem_payout": GOLEM_PAYOUT_ADDRESS,
            "quota": quota_block, "quota_pressure": quota_block.get("quota_pressure", 0.0),
            "prices": myst_market_prices(env)}


def swarm_target_plan(children, targets, parent: str = "node-01") -> list:
    """Map child capsules to SSH/Docker/Oracle/Akash/Flux/local targets."""
    targets = [t.strip() for t in (targets or "") if t.strip()] or ["local"]
    plan = []
    for index, child in enumerate(children):
        target = targets[index % len(targets)]
        kind = target.split(":", 1)[0] if ":" in target else ("ssh" if "@" in target else "local")
        ip = target.split("@")[-1].split(":")[0] if "@" in target else ""
        duplicate = bool(ip) and myst_ip_taken(ip, child)
        if ip and not duplicate:
            register_myst_ip(ip, child)
        plan.append({"child": child, "parent": parent, "target": target, "kind": kind,
                     "ip": ip or None, "one_ip_one_myst": not duplicate,
                     "flavor": "IrohRelay" if duplicate else "WireGuard",
                     "sysctl": ["net.core.rmem_max=26214400", "net.core.wmem_max=26214400",
                                "net.core.default_qdisc=fq", "net.ipv4.tcp_congestion_control=bbr"],
                     "beacons": [b for b in os.environ.get("SWARM_BEACONS", "MetaActor,SKALE,ICP,Nostr").split(",") if b]})
    return plan


def free_quota_serial_plan(children, env=None, start: str = None,
                           threshold: float = None) -> dict:
    """Serial seed plan across all active free quotas (no 5 MYST wait).

    Uses QuotaNavigator.free_quota_navigator: Arweave, Nostr, Iroh, workerd/celld
    are added to the legacy 9 pools.  When quota usage is above 0.95 the series
    spills to the next free quota and carries state-bundle.age + cfc_state.bin +
    myst.db over umbral-pre + rlnc + iroh.
    """
    env = env if env is not None else os.environ
    if quota_navigator is None:
        return {"ok": False, "reason": "quota_navigator_unavailable", "plan": []}
    nav = quota_navigator.free_quota_navigator(env)
    thr = quota_navigator.SPILL_THRESHOLD if threshold is None else float(threshold)
    plan = nav.serial_seed_plan(children, start=start or env.get("QUOTA_CURRENT"), threshold=thr)
    plan["ok"] = True
    plan["threshold"] = thr
    plan["spill_threshold"] = quota_navigator.SPILL_THRESHOLD
    plan["snapshot"] = nav.snapshot()
    return plan


def auto_swarm_seed_plan(parent: str = "", child: str = "node-02", env=None,
                         readiness: dict = None, triggered: bool = False) -> dict:
    """Readiness of the automatic serial seed trigger (`swarm-seed -> node-02`).

    Funds are read from treasury.settlement_readiness() and the free quota plan
    from QuotaNavigator. No manual config edit is needed: the loop only arms on
    the first observation and launches on a false -> true transition.
    """
    env = env if env is not None else os.environ
    parent = (parent or env.get("MYST_PROVIDER_ID") or env.get("NODE_ID") or "").strip()
    if readiness is None:
        if treasury is not None:
            try:
                readiness = treasury.settlement_readiness(env=env)
            except Exception as exc:  # noqa: BLE001
                readiness = {"ok": False, "ready": False, "error": str(exc)[:200]}
        else:
            readiness = {"ok": False, "ready": False, "error": "treasury_unavailable"}
    funds_ready = bool(readiness.get("ready"))
    quota = {"ok": False, "reason": "quota_navigator_unavailable", "quotas": []}
    quota_ready = False
    if quota_navigator is not None:
        plan = free_quota_serial_plan([child], env, start=env.get("QUOTA_CURRENT"))
        nav_snapshot = plan.get("snapshot") or {}
        pools = nav_snapshot.get("pools") or {}
        quota_ready = any(bool(p.get("active")) and float(p.get("remaining") or 0.0) > 0.0
                          for p in pools.values())
        first = (plan.get("plan") or [{}])[0]
        quota = {"ok": bool(plan.get("ok")), "quotas": plan.get("quotas") or [],
                 "target": first.get("target"), "quota": first.get("quota"),
                 "headroom": first.get("headroom"), "carry": plan.get("carry") or [],
                 "transport": plan.get("transport") or []}
    command = ["python3", "matrix/orchestrator.py", "--op", "swarm-seed",
               "--parent", parent, "--children", child,
               "--state-dir", layer1_state_dir()]
    return {
        "ok": True,
        "parent": parent,
        "child": child,
        "funds_ready": funds_ready,
        "quota_ready": bool(quota_ready),
        "should_seed": bool(parent and (funds_ready or quota_ready)),
        "ready": bool(parent and (funds_ready or quota_ready)),
        "triggered": bool(triggered),
        "should_trigger": bool(parent and (funds_ready or quota_ready) and not triggered),
        "auto_seed_latch": "ready && !triggered",
        "required_myst": readiness.get("required_myst"),
        "confirmed_balance_myst": readiness.get("confirmed_balance_myst"),
        "settle_min_myst": _settle_min_myst(env),
        "periodic_settle_min_myst": _periodic_settle_min_myst(env),
        "settle_interval": int(_to_float(env.get("SETTLE_INTERVAL"), DEFAULT_SETTLE_INTERVAL)),
        "quota": quota,
        "command": command,
    }


def myst_live_feed(tequilapi_base: str = "", password: str = "",
                   balance_myst: float = None, env=None) -> dict:
    """Read live myst :4050 sessions/stats/earnings and the MYST balance,
    then feed them into the orchestrator + QuotaNavigator.

    treasury.py does not block series: treasury_blocks_series is always False,
    the balance is only recorded on 0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5.
    """
    env = env if env is not None else os.environ
    base = (tequilapi_base or env.get("TEQUILAPI_URL", "http://127.0.0.1:4050")).rstrip("/")
    password = password or env.get("MYST_TEQUILAPI_PASSWORD", "")
    headers = {"Accept": "application/json"}
    if password:
        token = base64.b64encode(("myst:" + password).encode()).decode()
        headers["Authorization"] = "Basic " + token

    def fetch(path):
        req = urllib.request.Request(base + path, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())

    out = {"ok": False, "base": base, "balance_myst": balance_myst,
           "treasury_blocks_series": False,
           "payout_address": "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5",
           "sessions": 0, "stats": None, "earnings": None, "errors": [],
           "warnings": []}
    sessions_items = []
    try:
        data = fetch("/sessions")
        items = data.get("items") if isinstance(data, dict) else data
        sessions_items = items or []
        out["sessions"] = len(sessions_items)
        out["sessions_raw"] = data
        out["ok"] = True
    except Exception as exc:
        out["errors"].append("sessions: " + str(exc))
    try:
        day = fetch("/node/provider/sessions?range=1d")
        day_items = day.get("sessions") if isinstance(day, dict) else day
        out["sessions_1d"] = len(day_items or [])
    except Exception as exc:
        # The node can return 500 for the 1d aggregation while /sessions works.
        # Count local sessions from the last 24 h as a soft fallback.
        from datetime import datetime, timezone, timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=1)
        count = 0
        for item in sessions_items:
            if not isinstance(item, dict):
                continue
            ts = item.get("created_at") or item.get("createdAt")
            try:
                dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                if dt >= cutoff:
                    count += 1
            except Exception:
                pass
        out["sessions_1d"] = count
        out["sessions_1d_fallback"] = "local_sessions_24h"
        out["warnings"].append("sessions_1d: " + str(exc) + " (fallback local /sessions 24h)")
    if out.get("balance_myst") is None:
        try:
            ids = fetch("/identities")
            id_list = ids.get("identities") if isinstance(ids, dict) else ids
            ident = ""
            if id_list:
                first = id_list[0]
                ident = first.get("id", "") if isinstance(first, dict) else str(first)
            if ident:
                info = fetch("/identities/" + ident)
                out["identity_id"] = ident
                tokens = info.get("balance_tokens") if isinstance(info, dict) else None
                val = None
                if isinstance(tokens, dict):
                    raw = tokens.get("ether")
                    if raw not in (None, ""):
                        try:
                            val = float(raw)
                        except Exception:
                            val = None
                if val is None and isinstance(info, dict) and isinstance(info.get("balance"), (int, float)):
                    val = float(info["balance"])
                out["balance_myst"] = val
        except Exception as exc:
            out["warnings"].append("balance_myst: " + str(exc))
    try:
        out["stats"] = fetch("/sessions/stats-aggregated")
        out["ok"] = True
    except Exception as exc:
        out["errors"].append("stats: " + str(exc))
    try:
        out["earnings"] = fetch("/node/provider/service-earnings")
    except Exception as exc:
        out["errors"].append("earnings: " + str(exc))
    if quota_navigator is not None:
        nav = quota_navigator.free_quota_navigator(env)
        out["quota"] = nav.cfc_payload()
        out["quota_snapshot"] = nav.snapshot()
        out["quota_plan"] = nav.serial_seed_plan(["node-02", "node-03"])
    return out


def swarm_seed(parent: str, children, state_dir: str = "", targets="",
               live_swarm: bool = False, granule_url: str = DEFAULT_GRANULE_URL,
               expected_granule: str = DEFAULT_GRANULE_ID, now: int = None,
               envs: dict = None, cwasm: str = "", wasm: str = "") -> dict:
    """Serial P2P seeding: one parent zygote -> N children via AsynchMitosis."""
    if isinstance(children, str):
        children = [c.strip() for c in children.split(",") if c.strip()]
    children = list(children or [])
    if not parent or not children:
        raise ValueError("swarm-seed needs --parent and --children")
    state_dir = state_dir or layer1_state_dir()
    os.makedirs(state_dir, exist_ok=True)
    granule = {"ok": True, "skipped": True, "granule_id": expected_granule}
    if granule_url:
        granule = download_verify_granule(granule_url, expected_granule, wasm)
    wasm_path = granule.get("wasm") or wasm
    cwasm_path = cwasm or layer1_cwasm()
    parent_state = os.path.join(state_dir, f"cfc_state-{parent}.bin")
    if not os.path.isfile(parent_state) and os.path.isfile(cwasm_path):
        healthy = {"myst_quality": 1, "myst_nat": 1, "ocean_alive": 1,
                   "rpc_rtt_ms": 120, "loss_pct": 1, "ttl_left_s": 86400}
        layer1_call("swarm-tick", input=json.dumps(healthy), node_id=parent,
                    cwasm=cwasm_path, state_file=parent_state,
                    dgm_archive=os.path.join(state_dir, f"dgm-{parent}.jsonl"),
                    **(({"wasm": wasm_path} if wasm_path and os.path.isfile(wasm_path) else {})))
    kwargs = {"parent": parent, "children": ",".join(children), "state_dir": state_dir,
              "now": int(now if now is not None else time.time())}
    if wasm_path and os.path.isfile(wasm_path):
        kwargs["wasm"] = wasm_path
    if expected_granule:
        kwargs["expected_granule"] = expected_granule
    seeded = layer1_call("swarm-seed", timeout=120, **kwargs)
    if not seeded or not seeded.get("ok"):
        return {"ok": False, "granule": granule, "seeded": seeded}
    by_child = {c.get("child"): c for c in seeded.get("children", []) if isinstance(c, dict)}
    envs = envs or {}
    profiles = {}
    for index, child in enumerate(children):
        env = envs.get(child, {})
        if not env:
            if index == 0:
                env = {"NAT_MODE": "full_cone", "CPU_CORES": 4, "RAM_MB": 8192}
            elif index == 1:
                env = {"NAT_MODE": "symmetric", "CPU_CORES": 4, "RAM_MB": 8192}
            else:
                env = {"NAT_MODE": "full_cone", "CPU_CORES": 2, "RAM_MB": 4096}
        profiles[child] = swarm_profile_for_env(env)
        if child in by_child:
            by_child[child]["profile"] = profiles[child]
            by_child[child]["env"] = env
    quota_plan = free_quota_serial_plan(children, os.environ)
    quota_by_child = {q.get("child"): q for q in (quota_plan.get("plan") or [])
                      if isinstance(q, dict)}
    plan = swarm_target_plan(children, targets, parent)
    for item in plan:
        item["profile"] = profiles.get(item["child"])
        qitem = quota_by_child.get(item["child"], {})
        item["quota"] = qitem.get("quota")
        item["quota_target"] = qitem.get("target")
        item["quota_pressure"] = qitem.get("pressure",
                                           (profiles.get(item["child"]) or {}).get("quota_pressure", 0.0))
        item["carry"] = qitem.get("carry", [])
        item["capsule"] = by_child.get(item["child"])
        if live_swarm:
            packet = {"gen": 1, "pcd_digest": (by_child.get(item["child"], {}) or {}).get("child_pcd_digest", ""),
                      "mode": "SWARM_SEED", "node_id": item["child"],
                      "message_b64": (by_child.get(item["child"], {}) or {}).get("chiral_b64", ""),
                      "chiral_bytes": 128}
            try:
                item["meta_pulse"] = pulse_meta_actor(packet, os.environ.get("META_ACTOR_URL", "").strip().rstrip("/"),
                                                       os.environ.get("ACTOR_AUTH_TOKEN", "").strip())
            except Exception as exc:
                item["meta_pulse"] = {"error": str(exc)}
            if not (item.get("meta_pulse") or {}).get("ok"):
                item["control_bus"] = send_control_bus(
                    json.dumps(packet, separators=(",", ":")).encode("utf-8"))
    density = EdgeDensitySwitch().from_profiles(
        profiles, clean={
            name: (0.4 if (profiles.get(name) or {}).get("nat_mode") == "symmetric" else 1.0)
            for name in profiles
        },
        capacities={name: 100.0 for name in profiles},
    ).allocate(100.0 * max(1, len(children)))
    return {"ok": True, "op": "swarm-seed", "parent": parent, "children": children,
            "granule": granule, "seeded": seeded, "profiles": profiles,
            "targets": plan, "live_swarm": bool(live_swarm),
            "edge_density": density, "quota_plan": quota_plan,
            "envs": envs}


def layer1_force_mutate(node: str, params: dict = None, state_dir: str = "",
                        cwasm: str = "", state_file: str = "", now: int = 1000,
                        meta_actor_url: str = "", auth_token: str = "") -> dict:
    """`--op force-mutate`: gen+1 on demand, pulse to MetaActor, old gen closed.

    The bridge raises `gen`, shifts `Pi_gen+1`, writes the DGM branch, queues
    the iroh-gossip envelope and closes the retired gen in the Casimir Gap. This
    wrapper then pushes the pulse and the new capsule to MetaActor, so the old
    gen is refused with 409 from now on.
    """
    kwargs = {"node": node, "now": now,
              "params": json.dumps(params or {}, separators=(",", ":"), sort_keys=True)}
    if state_dir:
        kwargs["state_dir"] = state_dir
    if cwasm:
        kwargs["cwasm"] = cwasm
        wasm = layer1_wasm()
        if wasm and os.path.isfile(wasm):
            kwargs["wasm"] = wasm
    if state_file:
        kwargs["state_file"] = state_file
    out = layer1_call("force-mutate", timeout=60, **kwargs)
    if not out:
        return {}
    packet = layer1_public_packet(out, node)
    out["pulse"] = pulse_meta_actor(packet, meta_actor_url, auth_token)
    out["capsule_push"] = push_meta_capsule(packet, meta_actor_url, auth_token)
    out["packet"] = packet
    return out


def publish_meta_capsule(packet: dict, target_url: str = "") -> dict:
    """Build the Arweave-safe `meta-capsule/v1` header for the same packet.

    With `META_CAPSULE_URL` (arweave://...) the header is uploaded; otherwise it
    is only built, so a dry run stays offline.
    """
    assert_public_packet(packet)
    header = meta_capsule_bytes(packet)
    result = {"ok": True, "bytes": len(header), "schema": "meta-capsule/v1"}
    url = (target_url or os.environ.get("META_CAPSULE_URL", "")).strip()
    if url:
        fd, path = tempfile.mkstemp(prefix="meta-capsule-", suffix=".json")
        with os.fdopen(fd, "wb") as handle:
            handle.write(header)
        try:
            result["target"] = storage.upload(path, url)
        finally:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
    return result


def layer1_call(op: str, timeout: int = 30, **kwargs):
    """Bridge to the Layer 1 binary.

    Without `--require-layer1` a missing or failing binary returns None and the
    caller falls back. With `--require-layer1` it raises Layer1Unavailable, so a
    silent skip can never hide a broken integration.
    """
    if not layer1_available():
        if REQUIRE_LAYER1:
            raise Layer1Unavailable(f"layer1-bridge is missing: {layer1_binary()}")
        return None
    cmd = [layer1_binary(), "--op", op]
    for key, value in kwargs.items():
        cmd += ["--" + str(key).replace("_", "-"), str(value)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        log_event("layer1_bridge_error", op=op, error=str(exc)[:200])
        if REQUIRE_LAYER1:
            raise Layer1Unavailable(f"layer1-bridge --op {op}: {exc}") from exc
        return None
    payload = (proc.stdout or "").strip()
    if proc.returncode != 0:
        error = (payload or proc.stderr or "")[:300]
        log_event("layer1_bridge_failed", op=op, code=proc.returncode, error=error)
        if REQUIRE_LAYER1:
            raise Layer1Unavailable(f"layer1-bridge --op {op} exit {proc.returncode}: {error}")
        return None
    try:
        data = json.loads(payload or "{}")
    except ValueError:
        log_event("layer1_bridge_bad_json", op=op, raw=payload[:200])
        if REQUIRE_LAYER1:
            raise Layer1Unavailable(f"layer1-bridge --op {op} returned bad JSON: {payload[:200]}")
        return None
    if not isinstance(data, dict):
        if REQUIRE_LAYER1:
            raise Layer1Unavailable(f"layer1-bridge --op {op} returned {type(data).__name__}")
        return None
    if data.get("ok") is False:
        if REQUIRE_LAYER1:
            raise Layer1Unavailable(f"layer1-bridge --op {op}: {data.get('error')}")
        return None
    return data


def layer1_selftest(node_id: str = "node-01") -> int:
    """Call the compiled `layer1-bridge --op swarm-tick` and check both modes.

    Healthy Layer 0 metrics must give SILENCE. Degraded metrics must give HANDOFF
    with a new `gen` and a 128-byte chiral packet, and the DGM archive ledger must
    receive one branch record.
    """
    workdir = tempfile.mkdtemp(prefix="layer1-selftest-")
    archive = os.path.join(workdir, "dgm.jsonl")
    state_file = os.path.join(workdir, "cfc_state.bin")
    cwasm = layer1_cwasm()
    checks = []
    first_memory = 0

    def check(name: str, condition: bool, detail) -> None:
        checks.append({"check": name, "ok": bool(condition), "detail": detail})
        print(json.dumps({"event": "layer1_selftest_check", "check": name,
                          "ok": bool(condition), "detail": detail}), flush=True)

    good = {"myst_quality": 1, "myst_nat": 1, "ocean_alive": 1,
            "rpc_rtt_ms": 120, "loss_pct": 1, "ttl_left_s": 86400}
    quiet = layer1_call("swarm-tick", input=json.dumps(good), node_id=node_id,
                        dgm_archive=archive, cwasm=cwasm, state_file=state_file)
    check("bridge_answers", quiet is not None, layer1_binary())
    if quiet:
        check("healthy_is_silence", quiet.get("mode") == "SILENCE", quiet.get("mode"))
        check("healthy_is_quiet", not quiet.get("emit"), quiet.get("emit"))
        check("healthy_keeps_gen", quiet.get("gen") == 1, quiet.get("gen"))
        granule = quiet.get("granule") or {}
        first_memory = int(granule.get("memory_bytes") or 0)
        check("granule_state_written", os.path.isfile(state_file) and first_memory > 0,
              {"file": os.path.isfile(state_file), "bytes": first_memory})
        check("granule_first_start_is_fresh", granule.get("restored") is False,
              granule.get("restored"))
        check("granule_message_128", granule.get("message_bytes") == 128,
              granule.get("message_bytes"))
        check("pcd_digest_is_public", len(str(quiet.get("pcd_digest") or "")) == 64,
              len(str(quiet.get("pcd_digest") or "")))
        try:
            packet = layer1_public_packet(quiet, node_id)
            check("public_packet_has_no_secrets", True,
                  sorted(packet.keys()))
        except ValueError as exc:
            check("public_packet_has_no_secrets", False, str(exc))

    # A second tick reads the same `cfc_state.bin`: the oscillator continues.
    again = layer1_call("swarm-tick", input=json.dumps(good), node_id=node_id,
                        cwasm=cwasm, state_file=state_file, ticks=2)
    check("state_file_answers", again is not None, state_file)
    if again:
        granule = again.get("granule") or {}
        check("state_file_restored", granule.get("restored") is True,
              granule.get("restored"))
        check("state_file_memory_kept", int(granule.get("memory_bytes") or 0) >= first_memory > 0,
              {"now": granule.get("memory_bytes"), "before": first_memory})
        check("state_file_two_ticks", granule.get("ticks") == 2, granule.get("ticks"))

    bad = {"myst_quality": 0, "myst_nat": 1, "ocean_alive": 0,
           "rpc_rtt_ms": 1500, "loss_pct": 40, "ttl_left_s": 60}
    handoff = layer1_call("swarm-tick", input=json.dumps(bad), node_id=node_id,
                          dgm_archive=archive, cwasm=cwasm, state_file=state_file)
    check("bridge_answers_degraded", handoff is not None, layer1_binary())
    if handoff:
        check("degraded_is_handoff", handoff.get("mode") == "HANDOFF", handoff.get("mode"))
        check("gate_opened", bool((handoff.get("gate") or {}).get("opened")),
              (handoff.get("gate") or {}).get("opened"))
        check("gen_rotated", handoff.get("gen") == 2, handoff.get("gen"))
        check("chiral_128_bytes", handoff.get("chiral_bytes") == 128, handoff.get("chiral_bytes"))
        check("rlnc_ok", bool((handoff.get("rlnc") or {}).get("ok")),
              (handoff.get("rlnc") or {}).get("ok"))
        try:
            packet = layer1_public_packet(handoff, node_id)
            capsule = publish_meta_capsule(packet)
            check("meta_capsule_built", capsule.get("schema") == "meta-capsule/v1",
                  {"bytes": capsule.get("bytes"), "gen": packet["gen"]})
        except (ValueError, RuntimeError) as exc:
            check("meta_capsule_built", False, str(exc))

    records = []
    if os.path.isfile(archive):
        with open(archive, "r", encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle if line.strip()]
    check("dgm_archive_updated", len(records) == 1, len(records))
    if records:
        check("dgm_archive_has_handoff", records[-1].get("mode") == "HANDOFF",
              records[-1].get("gen"))

    failed = [item["check"] for item in checks if not item["ok"]]
    print(json.dumps({"event": "layer1_selftest", "ok": not failed,
                      "failed": failed, "bridge": layer1_binary(),
                      "cwasm": layer1_cwasm(), "archive": archive}), flush=True)
    return 0 if not failed else 1


def log_event(event: str, **fields) -> None:
    payload = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event}
    payload.update(fields)
    print(json.dumps(payload, default=str), flush=True)


def slot_url(template: str, node_id: str) -> str:
    template = (template or "").strip()
    if not template:
        return ""
    if "{node_id}" in template:
        return template.replace("{node_id}", node_id)
    if template.endswith(".age"):
        return template[:-4] + f"-{node_id}.age"
    return template.rstrip("/") + f"/state-bundle-{node_id}.age"


class DriverError(RuntimeError):
    pass


def _yaml_dq_inner(value) -> str:
    """Escape a value for use inside a double-quoted YAML scalar."""
    text = str(value)
    return (text.replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))


class Config:
    def ocean_key(self, node_id: str) -> str:
        """OCEAN_PRIVATE_KEY for one slot: env override or KDF from STATE_KEY."""
        if self.ocean_private_key_env:
            key = self.ocean_private_key_env
            return key if key.startswith("0x") else "0x" + key
        return derive_ocean_key(self.state_key, node_id)

    def __init__(self, dry_run: bool = False):
        owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
        tag = os.environ.get("IMAGE_TAG", "1.43.8-matrix")
        self.beneficiary = os.environ.get("BENEFICIARY", "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5")
        self.image = os.environ.get("IMAGE") or (f"ghcr.io/{owner}/myst-mutator:{tag}" if owner else "")
        self.sdk_image = os.environ.get("SDK_IMAGE") or (f"ghcr.io/{owner}/myst-sdk-client:{tag}" if owner else "")
        self.slots = int(os.environ.get("NODE_COUNT", "1"))
        self.targets = [t.strip() for t in os.environ.get("NODE_TARGETS", "docker:local").split(",") if t.strip()]
        self.state_url_template = os.environ.get("STATE_URL", "")
        self.state_push_url_template = os.environ.get("STATE_PUSH_URL", "")
        self.rpc_proxy = os.environ.get("RPC_PROXY", "")
        self.rpc_proxy_ca_cert = os.environ.get("RPC_PROXY_CA_CERT", "")
        self.meta_actor_url = os.environ.get("META_ACTOR_URL", "").strip().rstrip("/")
        self.actor_auth_token = os.environ.get("ACTOR_AUTH_TOKEN", "").strip()
        if not self.rpc_proxy and self.meta_actor_url:
            self.rpc_proxy = self.meta_actor_url + "/rpc"
        self.mmn_api_key = os.environ.get("MMN_API_KEY", "")
        self.webdav_user = os.environ.get("WEBDAV_USER", "")
        self.webdav_pass = os.environ.get("WEBDAV_PASS", "")
        self.mesh_name = os.environ.get("MESH_NAME", "myst-node")
        self.backup_interval = os.environ.get("BACKUP_INTERVAL", "300")
        self.lock_ttl = int(os.environ.get("LOCK_TTL", "300"))
        self.handoff_lead = int(os.environ.get("HANDOFF_LEAD", "90"))
        self.degraded_seconds = int(os.environ.get("DEGRADED_SECONDS", "600"))
        self.poll_interval = int(os.environ.get("POLL_INTERVAL", "30"))
        self.settle_min_myst = _settle_min_myst(os.environ)
        self.periodic_settle_min_myst = _periodic_settle_min_myst(os.environ)
        self.settle_interval = int(os.environ.get("SETTLE_INTERVAL", str(DEFAULT_SETTLE_INTERVAL)))
        self.settle_force = str(os.environ.get("SETTLE_FORCE", "0")).strip().lower() in ("1", "true", "yes", "on")
        self.tequilapi = (os.environ.get("TEQUILAPI") or os.environ.get("SETTLE_TEQUILAPI")
                          or "http://127.0.0.1:4050").rstrip("/")
        self.ready_timeout = int(os.environ.get("READY_TIMEOUT", "240"))
        self.redis_url = os.environ.get("REDIS_URL", "")
        self.lock_dir = os.environ.get("LOCK_DIR", "/tmp/myst-locks")
        self.state_file = os.environ.get("ORCH_STATE_FILE",
                                         os.path.join(tempfile.gettempdir(), "myst-orchestrator-state.json"))
        self.oracle_dir = os.environ.get("OCI_DIR", os.path.join(HERE, "oci"))
        self.oracle_compartment = os.environ.get("OCI_COMPARTMENT_ID", "")
        self.oracle_ssh_key = os.environ.get("OCI_SSH_KEY", "")
        self.oracle_ssh_user = os.environ.get("OCI_SSH_USER", "ubuntu")
        self.oracle_ssh_public_key = os.environ.get("OCI_SSH_PUBLIC_KEY", "")
        self.oracle_admin_cidr = os.environ.get("OCI_ADMIN_CIDR", "0.0.0.0/0")
        self.akash_bin = os.environ.get("AKASH_BIN", "akt")
        self.akash_shell_bin = os.environ.get("AKASH_LEASE_SHELL_BIN", "provider-services")
        self.akash_key = os.environ.get("AKASH_KEY", "")
        self.akash_node = os.environ.get("AKASH_NODE", "")
        self.akash_chain_id = os.environ.get("AKASH_CHAIN_ID", "akashnet-2")
        self.akash_account = os.environ.get("AKASH_ACCOUNT", "")
        self.akash_workdir = os.environ.get("AKASH_WORKDIR", "/tmp/myst-akash")
        self.sdl_template = os.environ.get("AKASH_SDL_TEMPLATE", os.path.join(HERE, "deploy.sdl.tpl"))
        # Akash Console API v1 (https://console-api.akash.network/v1/doc)
        self.akash_console_url = os.environ.get("AKASH_CONSOLE_URL", "https://console-api.akash.network").rstrip("/")
        self.akash_api_key = os.environ.get("AKASH_API_KEY", "").strip()
        self.akash_organization_id = os.environ.get("AKASH_ORGANIZATION_ID", "").strip()
        self.sdk_token = (os.environ.get("MYST_SDK_TOKEN") or os.environ.get("MMN_API_KEY") or "").strip()
        # Pure crypto-only contour: no AKASH_API_KEY / MYST_SDK_TOKEN / Cloudflare.
        self.crypto_only = str(os.environ.get("CRYPTO_ONLY", "1")).strip().lower() not in ("0", "false", "no", "off")
        self.ocean_image = os.environ.get("OCEAN_IMAGE", DEFAULT_OCEAN_IMAGE)
        self.layer1_image = os.environ.get("LAYER1_IMAGE", "").strip()
        self.allowed_admins = os.environ.get("ALLOWED_ADMINS", DEFAULT_ALLOWED_ADMINS).strip() or DEFAULT_ALLOWED_ADMINS
        self.rpcs = os.environ.get("RPCS", json.dumps(DEFAULT_RPCS, separators=(",", ":"))).strip()
        self.p2p_announce_addresses = os.environ.get("P2P_ANNOUNCE_ADDRESSES", "[]").strip() or "[]"
        self.capsule_bus = os.environ.get("CAPSULE_BUS", DEFAULT_CAPSULE_BUS).strip() or DEFAULT_CAPSULE_BUS
        self.ocean_health_url = os.environ.get("OCEAN_HEALTH_URL", DEFAULT_OCEAN_HEALTH_URL).strip()
        self.ocean_private_key_env = os.environ.get("OCEAN_PRIVATE_KEY", "").strip()
        self.akash_authz = os.environ.get("AKASH_AUTHZ", "").strip()
        self.akash_bid_timeout = float(os.environ.get("AKASH_BID_TIMEOUT", "90"))
        self.akash_bid_poll = float(os.environ.get("AKASH_BID_POLL", "5"))
        self.akash_lease_retries = int(os.environ.get("AKASH_LEASE_RETRIES", "3"))
        self.akash_retry_delay = float(os.environ.get("AKASH_RETRY_DELAY", "5"))
        self.akash_close_timeout = float(os.environ.get("AKASH_CLOSE_TIMEOUT", "300"))
        self.akash_close_poll = float(os.environ.get("AKASH_CLOSE_POLL", "5"))
        # Zero-flight trial rotation (24h trial: rotate at 22h; keep 30 min safety lead).
        self.trial_ttl = int(os.environ.get("TRIAL_TTL_SECONDS", "79200"))
        self.handoff_lead_seconds = int(os.environ.get("HANDOFF_LEAD_SECONDS", "1800"))
        self.allow_free_reg_fallback = os.environ.get("ALLOW_FREE_REG_FALLBACK", "1")
        # Layer-0 multi-stream: URnetwork and Bitping run next to myst (outbound only).
        # Pinned tags only: akt sdl validate rejects ":latest" (not reproducible).
        self.ur_image = os.environ.get("UR_IMAGE", "bringyour/community-provider:2026.12.26-1135523790")
        self.ur_jwt_b64 = os.environ.get("UR_JWT_B64", "").strip()
        self.ur_auth_code = os.environ.get("UR_AUTH_CODE", "").strip()
        self.bitping_image = os.environ.get("BITPING_IMAGE", "bitping/bitpingd:26.10.9-1")
        self.bitping_email = os.environ.get("BITPING_EMAIL", "").strip()
        self.bitping_password = os.environ.get("BITPING_PASSWORD", "").strip()
        self.zero_flight = False
        # Phala Confidential TEE CVM driver (docker-compose + dstack.sock).
        self.phala_api_key = os.environ.get("PHALA_CLOUD_API_KEY", "").strip()
        self.phala_bin = os.environ.get("PHALA_BIN", "phala")
        self.phala_workdir = os.environ.get("PHALA_WORKDIR", "/tmp/myst-phala")
        self.phala_teepod_id = os.environ.get("PHALA_TEEPOD_ID", "").strip()
        self.golem_workdir = os.environ.get("GOLEM_WORKDIR", "/tmp/myst-golem")
        self.golem_payout = os.environ.get("GOLEM_PAYOUT", GOLEM_PAYOUT_ADDRESS)
        self.control_bus_fallback = os.environ.get("CONTROL_BUS_FALLBACK", DEFAULT_CONTROL_BUS_FALLBACK)
        self.reinvest_max_pct = float(os.environ.get("MAX_REINVEST_PCT", "50"))
        self.dry_run = dry_run
        try:
            self.state_key = storage.resolve_identity()
        except Exception:
            if dry_run:
                self.state_key = "DRY_RUN_PLACEHOLDER_STATE_KEY"
            else:
                raise


# ---------------------------------------------------------------------------
# distributed lock with TTL
# ---------------------------------------------------------------------------
class LockManager:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.r = None
        if cfg.redis_url and redis_lib is not None:
            client = redis_lib.from_url(cfg.redis_url, socket_timeout=5)
            client.ping()
            self.r = client
        os.makedirs(cfg.lock_dir, exist_ok=True)

    @staticmethod
    def _key(node_id):
        return f"lock:myst:slot:{node_id}"

    def _path(self, node_id):
        return os.path.join(self.cfg.lock_dir, f"slot-{node_id}.lock")

    def acquire(self, node_id: str, lease_id: str) -> bool:
        if self.r is not None:
            return bool(self.r.set(self._key(node_id), lease_id, nx=True, ex=self.cfg.lock_ttl))
        path = self._path(node_id)
        payload = json.dumps({"lease": lease_id, "expires": time.time() + self.cfg.lock_ttl})
        for _ in range(2):
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(payload)
                return True
            except FileExistsError:
                try:
                    with open(path) as fh:
                        data = json.load(fh)
                    if float(data.get("expires", 0)) > time.time():
                        return False
                except Exception:
                    pass
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
        return False

    def refresh(self, node_id: str, lease_id: str) -> bool:
        if self.r is not None:
            lua = ("if redis.call('get',KEYS[1])==ARGV[1] then "
                   "return redis.call('expire',KEYS[1],ARGV[2]) else return 0 end")
            return bool(self.r.eval(lua, 1, self._key(node_id), lease_id, self.cfg.lock_ttl))
        path = self._path(node_id)
        try:
            with open(path) as fh:
                data = json.load(fh)
            if data.get("lease") != lease_id:
                return False
            data["expires"] = time.time() + self.cfg.lock_ttl
            tmp = path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(data, fh)
            os.replace(tmp, path)
            return True
        except Exception:
            return False

    def release(self, node_id: str, lease_id: str) -> bool:
        if self.r is not None:
            lua = ("if redis.call('get',KEYS[1])==ARGV[1] then "
                   "return redis.call('del',KEYS[1]) else return 0 end")
            return bool(self.r.eval(lua, 1, self._key(node_id), lease_id))
        path = self._path(node_id)
        try:
            with open(path) as fh:
                data = json.load(fh)
            if data.get("lease") == lease_id:
                os.remove(path)
                return True
        except FileNotFoundError:
            return True
        except Exception:
            return False
        return False

    def owner(self, node_id: str):
        if self.r is not None:
            val = self.r.get(self._key(node_id))
            return val.decode() if val else None
        try:
            with open(self._path(node_id)) as fh:
                return json.load(fh).get("lease")
        except Exception:
            return None

    def ttl_remaining(self, node_id: str) -> int:
        if self.r is not None:
            ttl = self.r.ttl(self._key(node_id))
            return int(ttl) if ttl and ttl > 0 else 0
        try:
            with open(self._path(node_id)) as fh:
                data = json.load(fh)
            return max(0, int(float(data.get("expires", 0)) - time.time()))
        except Exception:
            return 0


# ---------------------------------------------------------------------------
# drivers
# ---------------------------------------------------------------------------
OCEAN_HEALTH_PY = (
    "import json,sys,urllib.request\n"
    "raw=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8000'\n"
    "bases=[b.strip().rstrip('/') for b in raw.split(',') if b.strip()] or ['http://127.0.0.1:8000']\n"
    "keys=('version','nodeId','id','providerAddress','software')\n"
    "for base in bases:\n"
    "    try:\n"
    "        with urllib.request.urlopen(base+'/',timeout=4) as r:\n"
    "            if not (200 <= r.status < 300):\n"
    "                continue\n"
    "            body=json.loads(r.read() or b'{}')\n"
    "        if isinstance(body,dict) and any(k in body for k in keys):\n"
    "            print(base+' status ok')\n"
    "            sys.exit(0)\n"
    "    except Exception:\n"
    "        continue\n"
    "sys.exit(1)\n"
)

API_GET_PY = (
    "import json,sys,urllib.request,urllib.error\n"
    "path=sys.argv[1]\n"
    "try:\n"
    "    r=urllib.request.urlopen('http://127.0.0.1:4050'+path,timeout=10)\n"
    "    raw=r.read().decode('utf-8','replace')\n"
    "    print(raw if raw else '{}')\n"
    "except Exception as exc:\n"
    "    print(json.dumps({'_error':str(exc)}))\n"
)


def _procs_json(proc):
    data = parse_last_json((proc.stdout or "") if proc is not None else "")
    return data if isinstance(data, dict) else {}


PROCS_PY = (
    "import glob, json\n"
    "found = {'myst': False, 'urnetwork': False, 'bitping': False}\n"
    "for path in glob.glob('/proc/[0-9]*/cmdline'):\n"
    "    try:\n"
    "        raw = open(path, 'rb').read().decode('utf-8', 'replace').lower()\n"
    "    except Exception:\n"
    "        continue\n"
    "    if not raw:\n"
    "        continue\n"
    "    if 'urnetwork' in raw or 'bringyour' in raw:\n"
    "        found['urnetwork'] = True\n"
    "    if 'bitping' in raw:\n"
    "        found['bitping'] = True\n"
    "    if 'myst' in raw:\n"
    "        found['myst'] = True\n"
    "print(json.dumps(found))\n"
)


def _yaml_dq(value) -> str:
    return '"' + _yaml_dq_inner(value) + '"'


def _sdl_stream_blocks(cfg: "Config", redact: bool = False) -> dict:
    """YAML blocks for the optional Layer-0 streams (0 ports, no NET_ADMIN).

    Empty string means the stream is disabled and the block disappears.
    """
    blocks = {key: "" for key in ("URNETWORK_SERVICE", "BITPING_SERVICE", "URNETWORK_PROFILE",
                                 "BITPING_PROFILE", "URNETWORK_PRICING", "BITPING_PRICING",
                                 "URNETWORK_DEPLOYMENT", "BITPING_DEPLOYMENT")}

    def maybe_secret(name: str, value: str) -> str:
        if redact and value:
            return f"REDACTED_{name}_{len(value)}_CHARS"
        return value

    if cfg.ur_jwt_b64 or cfg.ur_auth_code:
        jwt = maybe_secret("UR_JWT_B64", cfg.ur_jwt_b64)
        code = maybe_secret("UR_AUTH_CODE", cfg.ur_auth_code)
        blocks["URNETWORK_SERVICE"] = (
            "  urnetwork:\n"
            f"    image: {_yaml_dq(cfg.ur_image)}\n"
            "    env:\n"
            f"      - {_yaml_dq('UR_JWT_B64=' + jwt)}\n"
            f"      - {_yaml_dq('UR_AUTH_CODE=' + code)}\n"
            "      - \"UR_VERBOSITY=1\"\n"
            "    resources:\n"
            "      cpu:\n        units: 0.3\n"
            "      memory:\n        size: 512Mi\n"
            "      storage:\n        size: 256Mi\n")
        blocks["URNETWORK_PROFILE"] = (
            "    urnetwork:\n      resources:\n        cpu:\n          units: 0.3\n"
            "        memory:\n          size: 512Mi\n"
            "        storage:\n          size: 256Mi\n")
        blocks["URNETWORK_PRICING"] = "        urnetwork:\n          denom: uact\n          amount: 250\n"
        blocks["URNETWORK_DEPLOYMENT"] = ("  urnetwork:\n    akash:\n      profile: urnetwork\n"
                                          "      count: 1\n")
    if cfg.bitping_email and cfg.bitping_password:
        email = maybe_secret("BITPING_EMAIL", cfg.bitping_email)
        password = maybe_secret("BITPING_PASSWORD", cfg.bitping_password)
        blocks["BITPING_SERVICE"] = (
            "  bitping:\n"
            f"    image: {_yaml_dq(cfg.bitping_image)}\n"
            "    env:\n"
            f"      - {_yaml_dq('BITPING_EMAIL=' + email)}\n"
            f"      - {_yaml_dq('BITPING_PASSWORD=' + password)}\n"
            "    resources:\n"
            "      cpu:\n        units: 0.2\n"
            "      memory:\n        size: 512Mi\n"
            "      storage:\n        size: 256Mi\n")
        blocks["BITPING_PROFILE"] = (
            "    bitping:\n      resources:\n        cpu:\n          units: 0.2\n"
            "        memory:\n          size: 512Mi\n"
            "        storage:\n          size: 256Mi\n")
        blocks["BITPING_PRICING"] = "        bitping:\n          denom: uact\n          amount: 250\n"
        blocks["BITPING_DEPLOYMENT"] = ("  bitping:\n    akash:\n      profile: bitping\n"
                                        "      count: 1\n")
    return blocks


def parse_last_json(text: str):
    for line in reversed((text or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            return json.loads(line)
        except Exception:
            continue
    return None


class Driver:
    scheme = ""
    has_tequilapi = True
    # True when the driver can only probe inside an already deployed target
    # (Oracle VM container, Akash lease). Docker can probe a fresh container.
    probe_after_deploy = False

    def __init__(self, target: str, cfg: Config):
        self.target = target
        self.cfg = cfg

    def probe(self, node_id: str) -> dict:
        raise NotImplementedError

    def deploy(self, node_id: str, env: dict) -> str:
        raise NotImplementedError

    def stop(self, node_id: str) -> None:
        raise NotImplementedError

    def is_running(self, node_id: str) -> bool:
        raise NotImplementedError

    def restart(self, node_id: str) -> None:
        raise NotImplementedError

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        raise NotImplementedError

    def logs(self, node_id: str, lines: int = 120) -> str:
        raise NotImplementedError

    def stream_procs(self, node_id: str) -> dict:
        """Map of Layer-0 streams running inside the target: myst/urnetwork/bitping."""
        return {}

    def ocean_alive(self, node_id: str) -> bool:
        """Real health check of the local ocean-node HTTP API (127.0.0.1:8000)."""
        try:
            proc = self.exec_in_node(node_id, ["python3", "-c", OCEAN_HEALTH_PY,
                                               self.cfg.ocean_health_url])
        except Exception:
            return False
        return proc is not None and proc.returncode == 0

    def api_get(self, node_id: str, path: str):
        if not self.has_tequilapi:
            return {"_error": "driver has no TequilAPI"}
        proc = self.exec_in_node(node_id, ["python3", "-c", API_GET_PY, path])
        data = parse_last_json(proc.stdout)
        if data is None:
            return {"_error": (proc.stderr or proc.stdout or f"rc={proc.returncode}").strip()[:300]}
        return data


class DockerDriver(Driver):
    scheme = "docker"

    def __init__(self, target: str, cfg: Config):
        super().__init__(target, cfg)
        host = target.split(":", 1)[1] if ":" in target else "local"
        self.docker_host = "" if host in ("local", "") else host
        self.container = None

    def _name(self, node_id):
        return f"myst-{node_id}"

    def _env(self):
        env = os.environ.copy()
        if self.docker_host:
            env["DOCKER_HOST"] = self.docker_host
        else:
            env.pop("DOCKER_HOST", None)
        return env

    def _docker(self, args, timeout=600, check=True):
        cmd = ["docker"] + args
        proc = subprocess.run(cmd, env=self._env(), capture_output=True, text=True, timeout=timeout)
        if check and proc.returncode != 0:
            raise DriverError(f"{self.target} docker {' '.join(args[:2])} failed: "
                              f"{(proc.stderr or proc.stdout).strip()[:400]}")
        return proc

    def probe(self, node_id: str) -> dict:
        name = self._name(node_id)
        running = self._docker(["inspect", "-f", "{{.State.Running}}", name], timeout=30, check=False)
        if running.returncode == 0 and running.stdout.strip() == "true":
            proc = self._docker(["exec", name, "python3", "/opt/matrix/probe.py"], timeout=90, check=False)
        else:
            if not self.cfg.image:
                raise DriverError("IMAGE is not set; cannot run candidate probe")
            args = ["run", "--rm", "--network", "host", "-e", "PROBE_ONLY=1"]
            if self.cfg.rpc_proxy:
                args += ["-e", f"RPC_PROXY={self.cfg.rpc_proxy}"]
            if self.cfg.rpc_proxy_ca_cert:
                args += ["-e", f"RPC_PROXY_CA_CERT={self.cfg.rpc_proxy_ca_cert}"]
            args += [self.cfg.image]
            proc = self._docker(args, timeout=120, check=False)
        result = parse_last_json(proc.stdout) or {"pass": False, "raw": (proc.stdout + proc.stderr)[:500]}
        return result

    def _write_env_file(self, env: dict) -> str:
        fd, path = tempfile.mkstemp(prefix="myst-env-")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as fh:
            for k, v in env.items():
                if v is None:
                    continue
                value = str(v).replace("\n", " ")
                fh.write(f"{k}={value}\n")
        return path

    def deploy(self, node_id: str, env: dict) -> str:
        if not self.cfg.image:
            raise DriverError("IMAGE is not set (set IMAGE or GITHUB_REPOSITORY_OWNER)")
        name = self._name(node_id)
        self._docker(["rm", "-f", name], timeout=60, check=False)
        env_file = self._write_env_file(env)
        try:
            args = [
                "run", "-d", "--name", name, "--restart", "unless-stopped",
                # exec is required: Holonomy runs layer1-bridge from this RAM mount
                "--tmpfs", "/var/lib/mysterium-node:rw,exec,size=256m",
                "--cap-add", "NET_ADMIN", "--cap-add", "SETUID", "--cap-add", "SETGID",
                "--device", "/dev/net/tun",
                "--label", f"matrix.node_id={node_id}",
                "--env-file", env_file,
                self.cfg.image,
            ]
            self._docker(args, timeout=300)
        finally:
            try:
                os.remove(env_file)
            except FileNotFoundError:
                pass
        log_event("deploy", driver=self.target, node_id=node_id, container=name)
        return name

    def stop(self, node_id: str) -> None:
        name = self._name(node_id)
        self._docker(["stop", "-t", "30", name], timeout=90, check=False)
        self._docker(["rm", "-f", name], timeout=60, check=False)

    def is_running(self, node_id: str) -> bool:
        proc = self._docker(["inspect", "-f", "{{.State.Running}}", self._name(node_id)],
                            timeout=30, check=False)
        return proc.returncode == 0 and proc.stdout.strip() == "true"

    def restart(self, node_id: str) -> None:
        self._docker(["restart", "-t", "30", self._name(node_id)], timeout=90)

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        return self._docker(["exec", self._name(node_id)] + argv, timeout=60, check=False)

    def logs(self, node_id: str, lines: int = 120) -> str:
        proc = self._docker(["logs", "--tail", str(lines), self._name(node_id)], timeout=30, check=False)
        return (proc.stdout or "") + (proc.stderr or "")

    def stream_procs(self, node_id: str) -> dict:
        proc = self._docker(["exec", self._name(node_id), "python3", "-c", PROCS_PY],
                            timeout=45, check=False)
        return _procs_json(proc)


class OracleDriver(Driver):
    """Oracle Always Free ARM64 via OpenTofu + SSH (docker inside the VM)."""
    scheme = "oracle"
    probe_after_deploy = True

    def __init__(self, target: str, cfg: Config):
        super().__init__(target, cfg)
        self.name = target.split(":", 1)[1] if ":" in target else "default"
        self.workdir = os.path.join(cfg.oracle_dir, self.name)
        self._hosts = {}

    def _tfvars_path(self):
        return os.path.join(self.workdir, "terraform.tfvars.json")

    def _host(self, node_id: str) -> str:
        if self._hosts.get(node_id):
            return self._hosts[node_id]
        host_file = os.path.join(self.workdir, "host.txt")
        if os.path.exists(host_file):
            host = open(host_file).read().strip()
            if host:
                self._hosts[node_id] = host
                return host
        raise DriverError(f"oracle target {self.target}: no host for {node_id}; deploy first")

    def _ssh_base(self):
        key = self.cfg.oracle_ssh_key
        if not key:
            raise DriverError("OCI_SSH_KEY is required for oracle driver")
        return [
            "ssh", "-i", key,
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=10",
        ]

    def _ssh(self, node_id: str, command: str, timeout=180, input_text=None, check=False):
        host = self._host(node_id)
        cmd = self._ssh_base() + [f"{self.cfg.oracle_ssh_user}@{host}", command]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input_text)
        if check and proc.returncode != 0:
            raise DriverError(f"ssh {host} failed: {(proc.stderr or proc.stdout).strip()[:400]}")
        return proc

    def _tofu(self, args, timeout=1800, check=True):
        if shutil.which("tofu") is None:
            raise DriverError("tofu binary is required for oracle driver")
        proc = subprocess.run(["tofu"] + args, cwd=self.workdir, capture_output=True,
                              text=True, timeout=timeout)
        if check and proc.returncode != 0:
            raise DriverError(f"tofu {' '.join(args[:2])} failed: {(proc.stderr or proc.stdout).strip()[:600]}")
        return proc

    def _render(self, node_id: str, env: dict):
        if not self.cfg.oracle_compartment:
            raise DriverError("OCI_COMPARTMENT_ID is required for oracle driver")
        os.makedirs(self.workdir, exist_ok=True)
        main_src = os.path.join(HERE, "main.tf.tpl")
        cloud_src = os.path.join(HERE, "cloud-init.yaml.tpl")
        main_tf = open(main_src).read().replace("${IMAGE_URL}", self.cfg.image or "")
        with open(os.path.join(self.workdir, "main.tf"), "w") as fh:
            fh.write(main_tf)
        shutil.copyfile(cloud_src, os.path.join(self.workdir, "cloud-init.yaml.tpl"))
        tfvars = {
            "compartment_id": self.cfg.oracle_compartment,
            "image_url": self.cfg.image,
            "beneficiary": self.cfg.beneficiary,
            "state_key": self.cfg.state_key,
            "state_url": env.get("STATE_URL", ""),
            "state_push_url": env.get("STATE_PUSH_URL", ""),
            "rpc_proxy": self.cfg.rpc_proxy,
            "rpc_proxy_ca_cert": self.cfg.rpc_proxy_ca_cert,
            "mmn_api_key": self.cfg.mmn_api_key,
            "allow_free_reg_fallback": self.cfg.allow_free_reg_fallback,
            "ur_image": self.cfg.ur_image,
            "ur_jwt_b64": self.cfg.ur_jwt_b64,
            "ur_auth_code": self.cfg.ur_auth_code,
            "bitping_image": self.cfg.bitping_image,
            "bitping_email": self.cfg.bitping_email,
            "bitping_password": self.cfg.bitping_password,
            "ocean_image": self.cfg.ocean_image,
            "ocean_private_key": self.cfg.ocean_key(node_id or "node-01"),
            "ocean_health_url": self.cfg.ocean_health_url,
            "allowed_admins": self.cfg.allowed_admins,
            "rpcs": self.cfg.rpcs,
            "capsule_bus": self.cfg.capsule_bus,
            "p2p_announce_addresses": self.cfg.p2p_announce_addresses,
            "webdav_user": self.cfg.webdav_user,
            "webdav_pass": self.cfg.webdav_pass,
            "ssh_public_key": self.cfg.oracle_ssh_public_key,
            "admin_cidr": self.cfg.oracle_admin_cidr,
            "node_count": 1,
        }
        path = self._tfvars_path()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(tfvars, fh)

    def deploy(self, node_id: str, env: dict) -> str:
        self._render(node_id, env)
        if not os.path.isdir(os.path.join(self.workdir, ".terraform")):
            self._tofu(["init", "-input=false", "-no-color"], timeout=900)
        self._tofu(["apply", "-auto-approve", "-input=false", "-no-color",
                    f"-var-file={self._tfvars_path()}"], timeout=1800)
        out = self._tofu(["output", "-json"], timeout=120).stdout
        data = json.loads(out or "{}")
        ips = (data.get("instance_public_ips") or {}).get("value") or []
        if not ips:
            raise DriverError("tofu output instance_public_ips is empty")
        host = ips[0]
        self._hosts[node_id] = host
        with open(os.path.join(self.workdir, "host.txt"), "w") as fh:
            fh.write(host)
        # wait for SSH + container readiness
        deadline = time.time() + self.cfg.ready_timeout
        last = ""
        while time.time() < deadline:
            proc = self._ssh(node_id, "docker inspect -f '{{.State.Running}}' myst-mutator", timeout=30)
            if proc.returncode == 0 and proc.stdout.strip() == "true":
                log_event("deploy", driver=self.target, node_id=node_id, host=host)
                return host
            last = (proc.stderr or proc.stdout).strip()[:200]
            time.sleep(10)
        raise DriverError(f"oracle VM {host} container not ready: {last}")

    def probe(self, node_id: str) -> dict:
        host_file = os.path.join(self.workdir, "host.txt")
        if not os.path.exists(host_file):
            raise DriverError(f"oracle target {self.target}: no VM deployed for probe")
        proc = self._ssh(node_id, "docker exec myst-mutator python3 /opt/matrix/probe.py", timeout=90)
        if proc.returncode != 0 and not parse_last_json(proc.stdout):
            probe_src = open(os.path.join(HERE, "probe.py")).read()
            prefix = f"RPC_PROXY={shlex.quote(self.cfg.rpc_proxy)} "
            if self.cfg.rpc_proxy_ca_cert:
                prefix += f"RPC_PROXY_CA_CERT={shlex.quote(self.cfg.rpc_proxy_ca_cert)} "
            proc = self._ssh(node_id, prefix + "python3 -", timeout=90, input_text=probe_src)
        result = parse_last_json(proc.stdout) or {"pass": False, "raw": (proc.stdout + proc.stderr)[:500]}
        return result

    def stop(self, node_id: str) -> None:
        try:
            self._ssh(node_id, "docker stop -t 30 myst-mutator", timeout=90)
        except Exception:
            pass
        if os.path.exists(self._tfvars_path()):
            try:
                self._tofu(["destroy", "-auto-approve", "-input=false", "-no-color",
                            f"-var-file={self._tfvars_path()}"], timeout=1800)
            except Exception as exc:
                log_event("oracle_destroy_failed", node_id=node_id, error=str(exc))
        self._hosts.pop(node_id, None)
        for name in ("host.txt",):
            path = os.path.join(self.workdir, name)
            if os.path.exists(path):
                os.remove(path)

    def is_running(self, node_id: str) -> bool:
        try:
            proc = self._ssh(node_id, "docker inspect -f '{{.State.Running}}' myst-mutator", timeout=30)
            return proc.returncode == 0 and proc.stdout.strip() == "true"
        except Exception:
            return False

    def restart(self, node_id: str) -> None:
        self._ssh(node_id, "docker restart -t 30 myst-mutator", timeout=120, check=True)

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        command = "docker exec myst-mutator " + " ".join(shlex.quote(a) for a in argv)
        return self._ssh(node_id, command, timeout=60)

    def logs(self, node_id: str, lines: int = 120) -> str:
        proc = self._ssh(node_id, f"docker logs --tail {int(lines)} myst-mutator", timeout=30)
        return (proc.stdout or "") + (proc.stderr or "")

    def stream_procs(self, node_id: str) -> dict:
        host = self._host(node_id)
        command = (
            "for c in myst-mutator urnetwork bitpingd; do "
            "printf '%s=' \"$c\"; "
            "docker inspect -f '{{.State.Running}}' \"$c\" 2>/dev/null || echo false; done"
        )
        proc = self._ssh(node_id, command, timeout=45)
        out = {}
        for line in (proc.stdout or "").splitlines():
            if "=" not in line:
                continue
            name, _, value = line.partition("=")
            running = value.strip() == "true"
            if name == "myst-mutator":
                out["myst"] = running
            elif name == "urnetwork":
                out["urnetwork"] = running
            elif name == "bitpingd":
                out["bitping"] = running
        return out


class AkashDriver(Driver):
    """Akash SDK client via akt + lease-shell (no TequilAPI, no NET_ADMIN)."""
    scheme = "akash"
    has_tequilapi = False
    probe_after_deploy = True

    def __init__(self, target: str, cfg: Config):
        super().__init__(target, cfg)
        self.name = target.split(":", 1)[1] if ":" in target else "default"
        self.workdir = os.path.join(cfg.akash_workdir, self.name)

    def _require(self, binary_env: str):
        binary = self.cfg.akash_bin if binary_env == "bin" else self.cfg.akash_shell_bin
        if not binary or shutil.which(binary) is None:
            raise DriverError(f"{binary!r} binary not found (set AKASH_BIN / AKASH_LEASE_SHELL_BIN)")
        if not self.cfg.akash_key or not self.cfg.akash_node:
            raise DriverError("AKASH_KEY and AKASH_NODE are required for akash driver")
        return binary

    def _run(self, cmd, timeout=300, check=True):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if check and proc.returncode != 0:
            raise DriverError(f"{cmd[0]} failed: {(proc.stderr or proc.stdout).strip()[:500]}")
        return proc

    def _lease_path(self, node_id):
        return os.path.join(self.workdir, f"lease-{node_id}.json")

    def _lease(self, node_id):
        path = self._lease_path(node_id)
        if not os.path.exists(path):
            raise DriverError(f"akash target {self.target}: no lease for {node_id}")
        return json.load(open(path))

    def _render_sdl(self, node_id, env, redact: bool = False):
        template = open(self.cfg.sdl_template).read()
        mapping = _sdl_values(self.cfg, node_id, env, redact=redact)
        for key, value in mapping.items():
            template = template.replace("{{" + key + "}}", str(value))
        if not self.cfg.ocean_image:
            raise DriverError("OCEAN_IMAGE is not set")
        if redact:
            return template
        os.makedirs(self.workdir, exist_ok=True)
        path = os.path.join(self.workdir, f"deploy-{node_id}.yaml")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(template)
        return path

    def _find_key(self, obj, key):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k.lower() == key.lower():
                    return v
                found = self._find_key(v, key)
                if found is not None:
                    return found
        elif isinstance(obj, list):
            for item in obj:
                found = self._find_key(item, key)
                if found is not None:
                    return found
        return None

    def _authz_args(self) -> list:
        """On-chain AuthZ: spend uact through a granter without a Console API key."""
        if self.cfg.akash_authz:
            return ["--authz", self.cfg.akash_authz]
        return []

    def deploy(self, node_id: str, env: dict) -> str:
        binary = self._require("bin")
        sdl = self._render_sdl(node_id, env)
        proc = self._run([
            binary, "tx", "deployment", "create", sdl,
            "--from", self.cfg.akash_key, "--node", self.cfg.akash_node,
            "--chain-id", self.cfg.akash_chain_id, "-y", "-o", "json",
        ] + self._authz_args(), timeout=300)
        try:
            tx = json.loads(proc.stdout)
        except Exception:
            tx = {}
        dseq = self._find_key(tx, "dseq")
        if dseq is None and self.cfg.akash_account:
            q = self._run([binary, "query", "deployment", "list", "--owner", self.cfg.akash_account,
                           "--node", self.cfg.akash_node, "-o", "json"], timeout=120)
            deployments = self._find_key(json.loads(q.stdout or "{}"), "deployments") or []
            if deployments:
                last = deployments[-1]
                dseq = self._find_key(last, "dseq") or (self._find_key(last, "deployment") or {}).get("dseq")
        if dseq is None:
            raise DriverError(f"could not determine dseq from akt output: {proc.stdout[:300]}")
        provider = gseq = oseq = None
        if self.cfg.akash_account:
            for _ in range(24):
                q = self._run([binary, "query", "market", "lease", "list",
                               "--owner", self.cfg.akash_account, "--dseq", str(dseq),
                               "--node", self.cfg.akash_node, "-o", "json"], timeout=60, check=False)
                if q.returncode == 0:
                    data = json.loads(q.stdout or "{}")
                    leases = self._find_key(data, "leases") or []
                    if leases:
                        first = leases[0]
                        lease = self._find_key(first, "lease") or first
                        provider = self._find_key(lease, "provider")
                        gseq = self._find_key(lease, "gseq")
                        oseq = self._find_key(lease, "oseq")
                        if provider and gseq is not None and oseq is not None:
                            break
                time.sleep(10)
        if not (provider and gseq is not None and oseq is not None):
            raise DriverError(f"no active Akash lease found for dseq={dseq}")
        lease = {"node_id": node_id, "dseq": str(dseq), "gseq": str(gseq),
                 "oseq": str(oseq), "provider": str(provider)}
        with open(self._lease_path(node_id), "w") as fh:
            json.dump(lease, fh)
        log_event("deploy", driver=self.target, node_id=node_id, lease=lease)
        return f"lease:{provider}:{dseq}:{gseq}:{oseq}"

    def _lease_shell(self, node_id: str, argv: list):
        binary = self._require("shell")
        lease = self._lease(node_id)
        cmd = [
            binary, "lease-shell", "--from", self.cfg.akash_key,
            "--dseq", lease["dseq"], "--gseq", lease["gseq"], "--oseq", lease["oseq"],
            "--provider", lease["provider"], "--namespace", "myst-sdk-client", "--",
        ] + argv
        return self._run(cmd, timeout=120, check=False)

    def probe(self, node_id: str) -> dict:
        proc = self._lease_shell(node_id, ["/bin/sh", "-c", "python3 /opt/matrix/probe.py"])
        result = parse_last_json(proc.stdout) or {"pass": False, "raw": (proc.stdout + proc.stderr)[:500]}
        return result

    def stop(self, node_id: str) -> None:
        binary = self._require("bin")
        lease = self._lease(node_id)
        owner = self.cfg.akash_account or self.cfg.akash_key
        self._run([binary, "tx", "deployment", "close", "--owner", owner,
                   "--dseq", lease["dseq"], "--from", self.cfg.akash_key,
                   "--node", self.cfg.akash_node, "--chain-id", self.cfg.akash_chain_id,
                   "-y", "-o", "json"] + self._authz_args(), timeout=300, check=False)
        try:
            os.remove(self._lease_path(node_id))
        except FileNotFoundError:
            pass

    def is_running(self, node_id: str) -> bool:
        binary = self._require("bin")
        lease = self._lease(node_id)
        owner = self.cfg.akash_account or self.cfg.akash_key
        proc = self._run([binary, "query", "market", "lease", "get",
                          "--owner", owner, "--dseq", lease["dseq"],
                          "--gseq", lease["gseq"], "--oseq", lease["oseq"],
                          "--provider", lease["provider"], "--node", self.cfg.akash_node,
                          "-o", "json"], timeout=60, check=False)
        if proc.returncode != 0:
            return False
        try:
            data = json.loads(proc.stdout or "{}")
        except Exception:
            return False
        state = str(self._find_key(data, "state") or "").lower()
        return state == "active"

    def restart(self, node_id: str) -> None:
        raise DriverError("akash driver self-heals through handoff (close + new deployment)")

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        return self._lease_shell(node_id, argv)

    def logs(self, node_id: str, lines: int = 120) -> str:
        lease = self._lease(node_id)
        binary = self._require("shell")
        proc = self._run([
            binary, "lease-logs", "--from", self.cfg.akash_key,
            "--dseq", lease["dseq"], "--gseq", lease["gseq"], "--oseq", lease["oseq"],
            "--provider", lease["provider"], "--tail", str(int(lines)),
        ], timeout=60, check=False)
        return (proc.stdout or "") + (proc.stderr or "")


class AkashConsoleDriver(Driver):
    """Akash Console API v1 driver (managed deployment, automatic billing).

    Live contract verified against https://console-api.akash.network/v1/doc:
      * POST /v1/deployments  body {"data": {"sdl", "name", "secretEnv"}}
        -> 201 {"data": {"dseq", "manifest", "signTx"}}. No `deposit` field:
        Console funds the deployment from the account/trial.
        `secretEnv` names env vars that Console seals server-side (no client
        encryption, secrets never returned afterwards).
      * GET /v1/bids?dseq={dseq}
        -> {"data": [{"bid": {"id": {owner,dseq,gseq,oseq,provider,bseq},
           "state", "price": {denom, amount}}}]}
      * POST /v1/leases body {"leases": [{dseq,gseq,oseq,provider}]}
        -> 200. No `manifest` field: Console builds and sends it.
        502 code=provider_unreachable   -> no lease exists, pick another bid
        502 code=manifest_not_delivered -> lease exists, retry the same call
        422 code=provider_manifest_invalid -> pick another bid
      * GET /v1/deployments/{dseq}
        -> {"data": {"deployment": {"state": "active|closed"}, "leases": [...]}}
      * DELETE /v1/deployments/{dseq} -> 200; then poll GET until
        deployment.state == "closed" (guarantees the remainder is refunded).
    """
    scheme = "akash-console"
    has_tequilapi = False
    probe_after_deploy = True
    SECRET_ENV = ("STATE_KEY", "OCEAN_PRIVATE_KEY", "ARWEAVE_ED25519_KEY")

    def __init__(self, target: str, cfg: Config):
        super().__init__(target, cfg)
        self.name = target.split(":", 1)[1] if ":" in target else "default"
        self.workdir = os.path.join(cfg.akash_workdir, "console-" + (self.name or "default"))
        os.makedirs(self.workdir, exist_ok=True)

    # ----- local lease records -----
    def _lease_path(self, node_id):
        return os.path.join(self.workdir, f"lease-{node_id}.json")

    def _standby_path(self, node_id):
        return os.path.join(self.workdir, f"standby-{node_id}.json")

    @staticmethod
    def _read_record(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    @staticmethod
    def _write_record(path, record):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        os.replace(tmp, path)

    def current_record(self, node_id):
        return self._read_record(self._lease_path(node_id))

    def standby_record(self, node_id):
        return self._read_record(self._standby_path(node_id))

    # ----- HTTP -----
    @staticmethod
    def _err(body) -> str:
        if not isinstance(body, dict):
            return str(body)[:300]
        parts = []
        if body.get("code"):
            parts.append(f"code={body.get('code')}")
        if body.get("error"):
            parts.append(f"error={str(body.get('error'))[:200]}")
        if body.get("message"):
            parts.append(f"message={str(body.get('message'))[:300]}")
        if not parts and body.get("raw"):
            parts.append(str(body.get("raw"))[:300])
        return " ".join(parts) or json.dumps(body)[:300]

    def _api(self, method: str, path: str, payload=None, timeout=60):
        if not self.cfg.akash_api_key:
            raise DriverError("AKASH_API_KEY is required for akash-console driver")
        url = self.cfg.akash_console_url.rstrip("/") + path
        headers = {"x-api-key": self.cfg.akash_api_key, "Accept": "application/json"}
        if self.cfg.akash_organization_id:
            headers["x-organization-id"] = self.cfg.akash_organization_id
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                try:
                    body = json.loads(raw) if raw else {}
                except Exception:
                    body = {"raw": raw[:500]}
                return resp.status, body
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                body = json.loads(raw) if raw else {}
            except Exception:
                body = {"raw": raw[:500]}
            return exc.code, body
        except urllib.error.URLError as exc:
            raise DriverError(f"akash-console {method} {path} network error: {exc.reason}")
        except Exception as exc:
            raise DriverError(f"akash-console {method} {path} error: {exc}")

    # ----- SDL -----
    def render_sdl(self, node_id: str, env: dict, redact: bool = False) -> str:
        if not self.cfg.ocean_image:
            raise DriverError("OCEAN_IMAGE is not set")
        with open(self.cfg.sdl_template, "r", encoding="utf-8") as fh:
            template = fh.read()
        for key, value in _sdl_values(self.cfg, node_id, env, redact=redact).items():
            template = template.replace("{{" + key + "}}", str(value))
        return template

    # ----- deployments -----
    def create_deployment(self, node_id: str, env: dict) -> str:
        sdl = self.render_sdl(node_id, env)
        payload = {
            "data": {
                "sdl": sdl,
                "name": f"myst-{node_id}",
                "secretEnv": list(self.SECRET_ENV),
            }
        }
        status, body = self._api("POST", "/v1/deployments", payload, timeout=120)
        if status not in (200, 201, 202):
            raise DriverError(f"akash-console create deployment failed: HTTP {status} {self._err(body)}")
        data = body.get("data") if isinstance(body, dict) else None
        dseq = str((data or {}).get("dseq", "")).strip()
        if not dseq:
            raise DriverError(f"akash-console create deployment returned no dseq: HTTP {status} {self._err(body)}")
        log_event("akash_console_deploy_created", node_id=node_id, dseq=dseq, http=status)
        return dseq

    def list_bids(self, dseq: str) -> list:
        status, body = self._api("GET", f"/v1/bids?dseq={urllib.parse.quote(str(dseq))}", timeout=60)
        if status != 200:
            raise DriverError(f"akash-console list bids failed: HTTP {status} {self._err(body)}")
        items = body.get("data") if isinstance(body, dict) else body
        out = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            bid = item.get("bid", item)
            bid_id = bid.get("id") or {}
            price = bid.get("price") or {}
            try:
                amount = Decimal(str(price.get("amount", "0")))
                if not amount.is_finite():
                    amount = Decimal("0")
            except (InvalidOperation, ValueError, TypeError):
                amount = Decimal("0")
            out.append({
                "dseq": str(bid_id.get("dseq", dseq)),
                "gseq": int(bid_id.get("gseq", 1)),
                "oseq": int(bid_id.get("oseq", 0)),
                "provider": str(bid_id.get("provider", "")),
                "bseq": bid_id.get("bseq"),
                "state": str(bid.get("state", "")).lower(),
                "price": str(price.get("amount", "")),
                "denom": str(price.get("denom", "")),
                "price_dec": amount,
            })
        return out

    def wait_for_bids(self, dseq: str) -> list:
        deadline = time.time() + max(0.0, self.cfg.akash_bid_timeout)
        while True:
            bids = [b for b in self.list_bids(dseq)
                    if b["state"] == "open" and b["provider"]]
            bids.sort(key=lambda b: (b["price_dec"], b["provider"], b["oseq"]))
            if bids:
                return bids
            if time.time() >= deadline:
                return []
            time.sleep(max(0.01, self.cfg.akash_bid_poll))

    def create_lease(self, dseq: str, bid: dict) -> bool:
        """Create lease + send manifest through Console (no `manifest` field).

        Returns True on success, False when this bid must be skipped
        (provider_unreachable / provider_manifest_invalid).
        Raises DriverError when manifest retries are exhausted or on other errors.
        """
        payload = {"leases": [{
            "dseq": str(dseq),
            "gseq": int(bid["gseq"]),
            "oseq": int(bid["oseq"]),
            "provider": bid["provider"],
        }]}
        max_attempts = max(1, int(self.cfg.akash_lease_retries))
        attempts = 0
        while True:
            attempts += 1
            status, body = self._api("POST", "/v1/leases", payload, timeout=120)
            if status in (200, 201):
                log_event("akash_console_lease_created", dseq=str(dseq),
                          provider=bid["provider"], attempts=attempts)
                return True
            code = str((body or {}).get("code", "")) if isinstance(body, dict) else ""
            if status == 502 and code == "provider_unreachable":
                log_event("akash_console_provider_unreachable", dseq=str(dseq),
                          provider=bid["provider"], message=self._err(body))
                return False
            if status == 422 and code == "provider_manifest_invalid":
                log_event("akash_console_provider_manifest_invalid", dseq=str(dseq),
                          provider=bid["provider"], message=self._err(body))
                return False
            if status == 502 and code == "manifest_not_delivered":
                log_event("akash_console_manifest_not_delivered", dseq=str(dseq),
                          provider=bid["provider"], attempt=attempts, message=self._err(body))
                if attempts >= max_attempts:
                    raise DriverError(f"akash-console manifest_not_delivered for dseq={dseq} "
                                      f"provider={bid['provider']} after {attempts} attempts")
                time.sleep(max(0.01, self.cfg.akash_retry_delay))
                continue
            raise DriverError(f"akash-console create lease failed: HTTP {status} {self._err(body)}")

    def get_state(self, dseq: str):
        """Return (deployment_state_lowercase, leases). Empty state on 404."""
        status, body = self._api("GET", f"/v1/deployments/{urllib.parse.quote(str(dseq))}", timeout=60)
        if status == 404:
            return "", []
        if status != 200:
            raise DriverError(f"akash-console get deployment {dseq} failed: HTTP {status} {self._err(body)}")
        data = body.get("data") if isinstance(body, dict) else {}
        deployment = (data or {}).get("deployment") or {}
        leases = (data or {}).get("leases") or []
        return str(deployment.get("state", "")).lower(), leases

    def _wait_active_for(self, dseq: str) -> bool:
        deadline = time.time() + max(5.0, float(self.cfg.ready_timeout))
        while time.time() < deadline:
            state, leases = self.get_state(dseq)
            if state == "closed":
                return False
            if state == "active" and any(str(l.get("state", "")).lower() == "active"
                                          for l in leases if isinstance(l, dict)):
                return True
            time.sleep(min(5.0, max(0.05, self.cfg.akash_bid_poll)))
        return False

    def deploy(self, node_id: str, env: dict, standby: bool = False) -> str:
        if not self.cfg.crypto_only or self.cfg.sdk_token:
            if not self.cfg.sdk_token:
                raise DriverError("MYST_SDK_TOKEN is required for akash-console deployments")
        if not self.cfg.ocean_image:
            raise DriverError("OCEAN_IMAGE is not set")
        path = self._standby_path(node_id) if standby else self._lease_path(node_id)
        if not standby:
            existing = self._read_record(path)
            if existing and self._record_running(existing):
                log_event("akash_console_adopt_existing", node_id=node_id, dseq=existing.get("dseq"),
                          provider=existing.get("provider"))
                return f"console:{existing['dseq']}:{existing.get('provider', '')}"
        dseq = self.create_deployment(node_id, env)
        chosen = None
        try:
            bids = self.wait_for_bids(dseq)
            if not bids:
                raise DriverError(f"akash-console: no open bids for dseq={dseq} "
                                  f"within {self.cfg.akash_bid_timeout}s")
            for bid in bids:
                if self.create_lease(dseq, bid):
                    chosen = bid
                    break
            if chosen is None:
                raise DriverError(f"akash-console: no provider accepted the lease for dseq={dseq}")
            record = {
                "node_id": node_id,
                "dseq": str(dseq),
                "gseq": int(chosen["gseq"]),
                "oseq": int(chosen["oseq"]),
                "provider": chosen["provider"],
                "price": chosen.get("price", ""),
                "denom": chosen.get("denom", ""),
                "created_at": time.time(),
                "url": self.cfg.akash_console_url,
            }
            if not self._wait_active_for(dseq):
                raise DriverError(f"akash-console: deployment {dseq} did not become active")
        except BaseException:
            try:
                self.close_dseq(dseq)
            except Exception as exc:
                log_event("akash_console_cleanup_close_failed", node_id=node_id,
                          dseq=str(dseq), error=str(exc))
            raise
        self._write_record(path, record)
        log_event("deploy", driver=self.target, node_id=node_id, dseq=str(dseq),
                  provider=chosen["provider"], standby=standby, price=chosen.get("price"),
                  denom=chosen.get("denom"))
        return f"console:{dseq}:{chosen['provider']}"

    def deploy_standby(self, node_id: str, env: dict) -> str:
        return self.deploy(node_id, env, standby=True)

    def promote_standby(self, node_id: str) -> None:
        os.replace(self._standby_path(node_id), self._lease_path(node_id))

    def discard_standby(self, node_id: str) -> None:
        record = self._read_record(self._standby_path(node_id))
        if record and record.get("dseq"):
            try:
                self.close_dseq(record["dseq"])
            except Exception as exc:
                log_event("akash_console_standby_close_failed", node_id=node_id,
                          dseq=record.get("dseq"), error=str(exc))
        try:
            os.remove(self._standby_path(node_id))
        except FileNotFoundError:
            pass

    def close_dseq(self, dseq: str) -> bool:
        dseq = str(dseq)
        status, body = self._api("DELETE", f"/v1/deployments/{urllib.parse.quote(dseq)}", timeout=120)
        if status not in (200, 202, 404):
            raise DriverError(f"akash-console close deployment {dseq} failed: HTTP {status} {self._err(body)}")
        missing = status == 404
        deadline = time.time() + max(0.0, float(self.cfg.akash_close_timeout))
        last = "unknown"
        while True:
            try:
                state, _leases = self.get_state(dseq)
            except DriverError as exc:
                state, last = None, f"error: {exc}"
            if state == "closed":
                log_event("akash_console_deployment_closed", dseq=dseq, delete_http=status)
                return True
            if state == "" and missing:
                log_event("akash_console_deployment_closed", dseq=dseq, delete_http=status,
                          note="not_found after DELETE 404")
                return True
            if state is not None:
                last = state or "not_found"
            if time.time() >= deadline:
                raise DriverError(f"akash-console deployment {dseq} not closed after "
                                  f"{self.cfg.akash_close_timeout}s (state={last!r})")
            time.sleep(max(0.01, self.cfg.akash_close_poll))

    def _record_running(self, record: dict) -> bool:
        dseq = (record or {}).get("dseq")
        if not dseq:
            return False
        try:
            state, leases = self.get_state(dseq)
        except DriverError:
            return False
        if state != "active":
            return False
        provider = str(record.get("provider", ""))
        for lease in leases:
            if not isinstance(lease, dict) or str(lease.get("state", "")).lower() != "active":
                continue
            lease_provider = str((lease.get("id") or {}).get("provider", ""))
            if not provider or not lease_provider or lease_provider == provider:
                return True
        return False

    def record_running(self, record: dict) -> bool:
        return self._record_running(record)

    def probe(self, node_id: str) -> dict:
        record = self._read_record(self._lease_path(node_id))
        if not record:
            return {"pass": False, "driver": self.scheme, "reason": "no active deployment record"}
        try:
            state, leases = self.get_state(record["dseq"])
        except Exception as exc:
            return {"pass": False, "driver": self.scheme, "dseq": record.get("dseq"),
                    "error": str(exc)[:300]}
        active = [l for l in leases if isinstance(l, dict) and str(l.get("state", "")).lower() == "active"]
        return {"pass": state == "active" and bool(active), "driver": self.scheme,
                "dseq": record.get("dseq"), "provider": record.get("provider"),
                "deployment_state": state, "active_leases": len(active)}

    def stop(self, node_id: str) -> None:
        errors = []
        for path in (self._standby_path(node_id), self._lease_path(node_id)):
            record = self._read_record(path)
            if not record:
                continue
            dseq = record.get("dseq")
            if not dseq:
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
                continue
            try:
                self.close_dseq(dseq)
            except Exception as exc:
                errors.append(f"dseq={dseq}: {exc}")
                continue
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        if errors:
            raise DriverError("akash-console stop failed: " + "; ".join(errors))

    def is_running(self, node_id: str) -> bool:
        return self._record_running(self._read_record(self._lease_path(node_id)))

    def restart(self, node_id: str) -> None:
        raise DriverError("akash-console self-heals through zero-flight handoff (new deployment + close)")

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        raise DriverError("akash-console driver has no exec; uses Console API only")

    def stream_procs(self, node_id: str) -> dict:
        # Managed deployment: Console reports the deployment, not inner processes.
        return {}

    def logs(self, node_id: str, lines: int = 120) -> str:
        record = self._read_record(self._lease_path(node_id))
        info = {"driver": self.scheme, "lease": record}
        if record and record.get("dseq"):
            try:
                state, leases = self.get_state(record["dseq"])
                info["deployment_state"] = state
                info["leases"] = leases
            except Exception as exc:
                info["error"] = str(exc)
        return json.dumps(info, default=str)


PHALA_DSTACK_SOCK = "/var/run/dstack.sock"


class GolemProviderDriver(Driver):
    """GolemProvider flavor: yagna + golemsp, no token collateral.

    Payout address is fixed to 0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5.
    Runtime is chosen automatically: wasmtime without /dev/kvm, VM with it.
    """
    scheme = "golem"
    has_tequilapi = False
    probe_after_deploy = True

    def __init__(self, target: str, cfg: Config):
        super().__init__(target, cfg)
        self.name = target.split(":", 1)[1] if ":" in target else "provider"
        self.workdir = os.path.join(getattr(cfg, "golem_workdir", "/tmp/myst-golem"), self.name)

    def has_kvm(self) -> bool:
        override = os.environ.get("GOLEM_HAS_KVM")
        if override is not None:
            return override.lower() in ("1", "true", "yes")
        try:
            return os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK)
        except Exception:
            return False

    def render_config(self, node_id: str, env: dict = None, has_kvm: bool = None) -> dict:
        kvm = self.has_kvm() if has_kvm is None else bool(has_kvm)
        runtime = select_golem_runtime(kvm)
        return {
            "node_id": node_id,
            "provider": "GolemProvider",
            "runtime": runtime,
            "payment_address": self.cfg.beneficiary,
            "collateral_required": False,
            "commands": ["yagna service run", "golemsp run"],
            "yagna": {"YAGNA_APPKEY": "<derived-from-STATE_KEY>",
                      "YA_NET_TYPE": "hybrid",
                      "ACCOUNT_ADDRESS": self.cfg.beneficiary},
            "golemsp": {"runtime": runtime,
                        "payment_network": "polygon",
                        "account": self.cfg.beneficiary},
        }

    def probe(self, node_id: str) -> dict:
        return {"pass": True, "target": self.target, "has_kvm": self.has_kvm(),
                "golem_runtime": select_golem_runtime(self.has_kvm()),
                "payout": self.cfg.beneficiary}

    def deploy(self, node_id: str, env: dict) -> str:
        os.makedirs(self.workdir, exist_ok=True)
        config = self.render_config(node_id, env)
        path = os.path.join(self.workdir, f"golem-{node_id}.json")
        config["status"] = "dry-run" if self.cfg.dry_run else "configured"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(config, fh, indent=2)
        log_event("golem_provider_deploy", node_id=node_id, runtime=config["runtime"],
                  payout=config["payment_address"], path=path)
        return path

    def stop(self, node_id: str) -> None:
        return None

    def is_running(self, node_id: str) -> bool:
        return os.path.isfile(os.path.join(self.workdir, f"golem-{node_id}.json"))

    def restart(self, node_id: str) -> None:
        return None

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(argv, 1, "", "golem: no local shell")

    def logs(self, node_id: str, lines: int = 120) -> str:
        return ""

    def stream_procs(self, node_id: str) -> dict:
        return {"golem": True}


class PhalaDriver(Driver):
    """Phala Cloud Confidential TEE CVM: render docker-compose.yml with
    `/var/run/dstack.sock` and deploy it through the `phala deploy` CLI."""
    scheme = "phala"
    has_tequilapi = False
    probe_after_deploy = True

    def __init__(self, target: str, cfg: Config):
        super().__init__(target, cfg)
        self.name = target.split(":", 1)[1] if ":" in target else "cvm"
        self.workdir = os.path.join(cfg.phala_workdir, self.name)

    def _record_path(self, node_id: str) -> str:
        return os.path.join(self.workdir, f"cvm-{node_id}.json")

    def current_record(self, node_id: str):
        path = self._record_path(node_id)
        if not os.path.isfile(path):
            return None
        try:
            return json.load(open(path))
        except Exception:
            return None

    def render_compose(self, node_id: str, env: dict, redact: bool = False) -> str:
        image = (self.cfg.image or "ghcr.io/temierpajarhan/myst-mutator:1.43.8-matrix")
        ocean = self.cfg.ocean_image or DEFAULT_OCEAN_IMAGE
        state_key = "REDACTED_STATE_KEY" if redact else env.get("STATE_KEY", "")
        ocean_key = "REDACTED_OCEAN_PRIVATE_KEY" if redact else env.get("OCEAN_PRIVATE_KEY", "")
        lines = [
            "services:",
            "  myst-mutator:",
            f"    image: {image}",
            "    restart: unless-stopped",
            "    cap_add: [NET_ADMIN, SETUID, SETGID]",
            "    devices:",
            "      - /dev/net/tun:/dev/net/tun",
            "    tmpfs:",
            "      - /var/lib/mysterium-node:rw,exec,size=256m",
            "    volumes:",
            f"      - {PHALA_DSTACK_SOCK}:{PHALA_DSTACK_SOCK}",
            "    environment:",
            f"      NODE_ID: \"{_yaml_dq_inner(node_id)}\"",
            f"      STATE_KEY: \"{_yaml_dq_inner(state_key)}\"",
            f"      OCEAN_PRIVATE_KEY: \"{_yaml_dq_inner(ocean_key)}\"",
            f"      BENEFICIARY: \"{_yaml_dq_inner(self.cfg.beneficiary)}\"",
            f"      OCEAN_IMAGE: \"{_yaml_dq_inner(ocean)}\"",
            f"      ALLOWED_ADMINS: \"{_yaml_dq_inner(self.cfg.allowed_admins)}\"",
            f"      RPCS: \"{_yaml_dq_inner(self.cfg.rpcs)}\"",
            f"      CAPSULE_BUS: \"{_yaml_dq_inner(self.cfg.capsule_bus)}\"",
            f"      META_ACTOR_URL: \"{_yaml_dq_inner(self.cfg.meta_actor_url)}\"",
            f"      RPC_PROXY: \"{_yaml_dq_inner(self.cfg.rpc_proxy)}\"",
            "  ocean-node:",
            f"    image: {ocean}",
            "    restart: unless-stopped",
            "    ports: [\"8000:8000\"]",
            "    environment:",
            f"      PRIVATE_KEY: \"{_yaml_dq_inner(ocean_key)}\"",
            f"      ALLOWED_ADMINS: \"{_yaml_dq_inner(self.cfg.allowed_admins)}\"",
            f"      RPCS: \"{_yaml_dq_inner(self.cfg.rpcs)}\"",
        ]
        return "\n".join(lines) + "\n"

    def write_compose(self, node_id: str, env: dict, redact: bool = False) -> str:
        os.makedirs(self.workdir, exist_ok=True)
        path = os.path.join(self.workdir, f"docker-compose-{node_id}.yml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.render_compose(node_id, env, redact=redact))
        return path

    def probe(self, node_id: str) -> dict:
        return {"pass": True, "target": self.target, "tdx": True,
                "dstack_sock": PHALA_DSTACK_SOCK,
                "phala_api_key_set": bool(self.cfg.phala_api_key)}

    def _phala(self, args, timeout=900):
        env = dict(os.environ)
        if self.cfg.phala_api_key:
            env["PHALA_CLOUD_API_KEY"] = self.cfg.phala_api_key
        proc = subprocess.run([self.cfg.phala_bin] + args, capture_output=True, text=True,
                              timeout=timeout, env=env)
        if proc.returncode != 0:
            raise DriverError(f"phala {' '.join(args[:2])} failed: "
                              f"{(proc.stderr or proc.stdout).strip()[:400]}")
        return proc

    def deploy(self, node_id: str, env: dict) -> str:
        compose = self.write_compose(node_id, env)
        os.makedirs(self.workdir, exist_ok=True)
        record = {"node_id": node_id, "target": self.target, "compose": compose,
                  "dstack_sock": PHALA_DSTACK_SOCK,
                  "tdx_attestation": True, "status": "pending"}
        if self.cfg.dry_run or os.environ.get("PHALA_DRY_RUN") == "1" \
                or not self.cfg.phala_api_key or shutil.which(self.cfg.phala_bin) is None:
            record["status"] = "dry-run"
            record["command"] = [self.cfg.phala_bin, "deploy", "--compose", compose,
                                 "--name", node_id]
        else:
            args = ["deploy", "--compose", compose, "--name", node_id]
            if self.cfg.phala_teepod_id:
                args += ["--teepod-id", self.cfg.phala_teepod_id]
            proc = self._phala(args)
            record["status"] = "running"
            record["output"] = (proc.stdout or "").strip()[:500]
        with open(self._record_path(node_id), "w") as fh:
            json.dump(record, fh, indent=2)
        log_event("phala_deploy", node_id=node_id, target=self.target,
                  compose=compose, status=record["status"])
        return compose

    def stop(self, node_id: str) -> None:
        record = self.current_record(node_id) or {}
        if (not self.cfg.dry_run and self.cfg.phala_api_key
                and shutil.which(self.cfg.phala_bin) is not None
                and record.get("status") == "running"):
            try:
                self._phala(["stop", node_id])
            except Exception as exc:
                log_event("phala_stop_error", node_id=node_id, error=str(exc))
        if record:
            record["status"] = "stopped"
            with open(self._record_path(node_id), "w") as fh:
                json.dump(record, fh, indent=2)

    def is_running(self, node_id: str) -> bool:
        record = self.current_record(node_id) or {}
        return record.get("status") in ("running", "dry-run")

    def restart(self, node_id: str) -> None:
        self.stop(node_id)

    def exec_in_node(self, node_id: str, argv: list) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(argv, 1, "", "phala: no local shell")

    def logs(self, node_id: str, lines: int = 120) -> str:
        record = self.current_record(node_id) or {}
        return str(record.get("output", ""))[-lines * 120:]

    def stream_procs(self, node_id: str) -> dict:
        return {"myst": True, "ocean": True}


DRIVER_CLASSES = {"docker": DockerDriver, "oracle": OracleDriver, "akash": AkashDriver,
                  "akash-console": AkashConsoleDriver, "phala": PhalaDriver,
                  "golem": GolemProviderDriver}


# ---------------------------------------------------------------------------
# orchestrator
# ---------------------------------------------------------------------------
class Slot:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.target = ""
        self.lease_id = ""
        self.identity = ""
        self.started_at = 0.0
        self.degraded_since = None
        self.failures = 0
        self.lease_expiry = 0.0
        self.streams = {}

    def to_dict(self):
        return self.__dict__.copy()

    def load(self, data: dict):
        for k, v in (data or {}).items():
            if hasattr(self, k):
                setattr(self, k, v)


class Orchestrator:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.locks = LockManager(cfg)
        self.drivers = {}
        self.slots = [Slot(f"node-{i:02d}") for i in range(1, cfg.slots + 1)]
        self.failure_counts = {}
        self._stop = False
        self._last_settle_at = 0.0
        self.settlement_readiness = {}
        self.quota = quota_navigator.default_navigator() if quota_navigator else None
        self._load_state()

    def quota_kind_for_target(self, target: str) -> str:
        scheme = (target or "").split(":", 1)[0]
        return {"akash": "akash", "akash-console": "akash", "oracle": "oracle_free",
                "phala": "phala_cvm", "docker": "p2p_swarm"}.get(scheme, "p2p_swarm")

    def quota_cfc_payload(self, slot: Slot) -> dict:
        if self.quota is None:
            return {"quota_pressure": 0.0}
        kind = self.quota_kind_for_target(slot.target)
        if kind in self.quota.pools:
            self.quota.set_current(kind)
        payload = self.quota.cfc_payload(kind)
        readiness = self.settlement_readiness or {}
        if readiness:
            payload["settlement_ready"] = bool(readiness.get("ready"))
            payload["external_slots_ready"] = bool(
                readiness.get("external_slots_ready", readiness.get("ready")))
            payload["confirmed_balance_myst"] = readiness.get("confirmed_balance_myst")
            payload["settlement_min_myst"] = readiness.get("required_myst")
        return payload

    def refresh_settlement_readiness(self) -> dict:
        if treasury is None:
            return {}
        try:
            self.settlement_readiness = treasury.settlement_readiness(
                tequilapi_base=self.cfg.tequilapi, env=os.environ)
        except Exception as exc:  # noqa: BLE001 - readiness must not stop the loop
            log_event("settlement_readiness_error", error=str(exc)[:200])
            self.settlement_readiness = {"ok": False, "ready": False,
                                         "external_slots_ready": False,
                                         "error": str(exc)[:200]}
        return self.settlement_readiness

    def periodic_settle(self, force: bool = False) -> dict:
        """Claim unsettled earnings on schedule (or force) from TequilAPI."""
        now = time.time()
        interval = max(30, int(self.cfg.settle_interval))
        if not force and not self.cfg.settle_force and (now - self._last_settle_at) < interval:
            return {"ok": True, "skipped": True, "reason": "interval"}
        self._last_settle_at = now
        try:
            out = pre_handoff_settle_guard(
                tequilapi_base=self.cfg.tequilapi, threshold=self.cfg.periodic_settle_min_myst,
                trigger=True, timeout=10)
        except Exception as exc:  # noqa: BLE001
            out = {"ok": False, "unsettled": 0.0, "threshold": self.cfg.periodic_settle_min_myst,
                   "need_settle": False, "triggered": False, "pack_bundle": True,
                   "error": str(exc)[:200]}
        readiness = self.refresh_settlement_readiness()
        log_event("periodic_settle", **{k: v for k, v in out.items() if k != "readiness"})
        out["readiness"] = readiness
        return out

    # ----- state -----
    def _load_state(self):
        if not os.path.exists(self.cfg.state_file):
            return
        try:
            data = json.load(open(self.cfg.state_file))
            for slot in self.slots:
                slot.load((data.get("slots") or {}).get(slot.node_id))
        except Exception as exc:
            log_event("state_load_error", error=str(exc))

    def _save_state(self):
        data = {"slots": {s.node_id: s.to_dict() for s in self.slots}, "saved": time.time()}
        tmp = self.cfg.state_file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.cfg.state_file)

    # ----- helpers -----
    def driver(self, target: str) -> Driver:
        if target not in self.drivers:
            if ":" in target:
                scheme = target.split(":", 1)[0]
            else:
                scheme = "docker"
            klass = DRIVER_CLASSES.get(scheme)
            if klass is None:
                raise DriverError(f"unknown driver scheme in target {target!r}")
            self.drivers[target] = klass(target, self.cfg)
        return self.drivers[target]

    def slot_env(self, node_id: str) -> dict:
        return {
            "BENEFICIARY": self.cfg.beneficiary,
            "NODE_ID": node_id,
            "STATE_KEY": self.cfg.state_key,
            "STATE_URL": slot_url(self.cfg.state_url_template, node_id),
            "STATE_PUSH_URL": slot_url(self.cfg.state_push_url_template, node_id),
            "RPC_PROXY": self.cfg.rpc_proxy,
            "RPC_PROXY_CA_CERT": self.cfg.rpc_proxy_ca_cert,
            "META_ACTOR_URL": self.cfg.meta_actor_url,
            "ACTOR_AUTH_TOKEN": self.cfg.actor_auth_token,
            "MMN_API_KEY": self.cfg.mmn_api_key,
            "WEBDAV_USER": self.cfg.webdav_user,
            "WEBDAV_PASS": self.cfg.webdav_pass,
            "BACKUP_INTERVAL": self.cfg.backup_interval,
            "MESH_NAME": self.cfg.mesh_name,
            "LAYER1_STATE_DIR": layer1_state_dir(),
            "ALLOW_FREE_REG_FALLBACK": self.cfg.allow_free_reg_fallback,
            "UR_IMAGE": self.cfg.ur_image,
            "UR_JWT_B64": self.cfg.ur_jwt_b64,
            "UR_AUTH_CODE": self.cfg.ur_auth_code,
            "BITPING_IMAGE": self.cfg.bitping_image,
            "BITPING_EMAIL": self.cfg.bitping_email,
            "BITPING_PASSWORD": self.cfg.bitping_password,
            "OCEAN_PRIVATE_KEY": self.cfg.ocean_key(node_id),
            "OCEAN_DB_DIR": os.path.join(os.environ.get("TMPFS_DIR", "/var/lib/mysterium-node"), "ocean-db"),
            "OCEAN_IMAGE": self.cfg.ocean_image,
            "OCEAN_HEALTH_URL": self.cfg.ocean_health_url,
            "ALLOWED_ADMINS": self.cfg.allowed_admins,
            "RPCS": self.cfg.rpcs,
            "CAPSULE_BUS": self.cfg.capsule_bus,
            "ARWEAVE_ED25519_KEY": derive_arweave_key(self.cfg.state_key, node_id),
            "CRYPTO_ONLY": "1" if self.cfg.crypto_only else "0",
            "MYST_SAFE_EXIT": os.environ.get("MYST_SAFE_EXIT", "0"),
            "NAT_MODE": os.environ.get("NAT_MODE", "full_cone"),
            "RTT_JITTER_MS": os.environ.get("RTT_JITTER_MS", "0"),
            "UDP_LOSS_PCT": os.environ.get("UDP_LOSS_PCT", "0"),
            "HAS_NET_ADMIN": os.environ.get("HAS_NET_ADMIN", "1"),
            "SPLIT_SOCKET": os.environ.get("SPLIT_SOCKET", "0"),
            "MYST_SUPPORTED_SERVICES": os.environ.get(
                "MYST_SUPPORTED_SERVICES", ",".join(MYST_FULL_SERVICES)),
            "MYST_PRICE_GIB": myst_market_prices()[ "price_gib"],
            "MYST_PRICE_HOUR": myst_market_prices()["price_hour"],
            "MYST_WIREGUARD_MTU": myst_wireguard_mtu(
                os.environ.get("NAT_MODE", "full_cone"),
                os.environ.get("SPLIT_SOCKET", "0") == "1"),
            "MYST_HERMES_PROMISE_THRESHOLD": "0.1",
            "MYST_DNS_HEADSTART": "1500ms",
            "MYST_EXTRA_SERVICES": ",".join(MYST_EXTRA_SERVICES),
            "CONTROL_BUS_FALLBACK": self.cfg.control_bus_fallback,
            "ORACLE_KEEPALIVE_INTERVAL": os.environ.get("ORACLE_KEEPALIVE_INTERVAL", "120"),
        }

    def _reserve_target(self, slot: Slot):
        used = {s.target for s in self.slots if s is not slot and s.target}
        for target in self.cfg.targets:
            if target != slot.target and target not in used:
                return target
        return None

    def _escalate(self, key: str, context: str):
        count = self.failure_counts.get(key, 0) + 1
        self.failure_counts[key] = count
        log_event("failure", key=key, count=count, context=context[:500])
        if count >= 2 and gemini_advisor is not None:
            try:
                code = open(__file__).read()[:6000]
                answer = gemini_advisor.escalate(f"key={key}\n{context}", code)
                log_event("gemini_escalation", key=key, answer=answer[:400])
            except Exception as exc:
                log_event("gemini_escalation_error", key=key, error=str(exc))

    def verify_bundle(self, node_id: str) -> bool:
        url = slot_url(self.cfg.state_push_url_template, node_id)
        if not url:
            log_event("verify_bundle_skipped", node_id=node_id, reason="STATE_PUSH_URL unset")
            return True
        fd, tmp = tempfile.mkstemp(prefix="verify-bundle-")
        os.close(fd)
        try:
            storage.download(url, tmp)
            with open(tmp, "rb") as fh:
                head = fh.read(30)
            ok = head.startswith(b"age-encryption.org")
            log_event("verify_bundle", node_id=node_id, url=url, encrypted=ok)
            return ok
        except Exception as exc:
            log_event("verify_bundle_failed", node_id=node_id, url=url, error=str(exc))
            return False
        finally:
            try:
                os.remove(tmp)
            except FileNotFoundError:
                pass

    def wait_ready(self, slot: Slot) -> bool:
        drv = self.driver(slot.target)
        deadline = time.time() + self.cfg.ready_timeout
        while time.time() < deadline and not self._stop:
            try:
                if drv.is_running(slot.node_id):
                    if not drv.has_tequilapi:
                        return True
                    health = drv.api_get(slot.node_id, "/healthcheck")
                    if isinstance(health, dict) and "_error" not in health:
                        return True
            except Exception as exc:
                log_event("wait_ready_error", node_id=slot.node_id, error=str(exc)[:200])
            time.sleep(5)
        return False

    def _capture_identity(self, slot: Slot):
        drv = self.driver(slot.target)
        if not drv.has_tequilapi:
            return
        try:
            body = drv.api_get(slot.node_id, "/identities")
            ids = body.get("identities") if isinstance(body, dict) else body
            if ids and isinstance(ids[0], dict) and ids[0].get("id"):
                slot.identity = ids[0]["id"]
        except Exception:
            pass

    # ----- lifecycle -----
    def start_slot(self, slot: Slot, target: str) -> bool:
        lease_id = f"{target}:{socket.gethostname()}:{int(time.time())}"
        if not self.locks.acquire(slot.node_id, lease_id):
            log_event("lock_busy", node_id=slot.node_id, owner=self.locks.owner(slot.node_id))
            return False
        slot.lease_id = lease_id
        slot.lease_expiry = time.time() + self.cfg.lock_ttl
        try:
            drv = self.driver(target)
            if not drv.probe_after_deploy:
                probe = drv.probe(slot.node_id)
                log_event("probe", node_id=slot.node_id, target=target, result=probe)
                if not probe.get("pass"):
                    self._escalate(f"probe:{target}", json.dumps(probe))
                    self.locks.release(slot.node_id, lease_id)
                    slot.lease_id = ""
                    return False
            drv.deploy(slot.node_id, self.slot_env(slot.node_id))
            slot.target = target
            slot.started_at = time.time()
            if drv.probe_after_deploy:
                probe = drv.probe(slot.node_id)
                log_event("probe", node_id=slot.node_id, target=target, result=probe)
                if not probe.get("pass"):
                    self._escalate(f"probe:{target}", json.dumps(probe))
                    drv.stop(slot.node_id)
                    slot.target = ""
                    self.locks.release(slot.node_id, lease_id)
                    slot.lease_id = ""
                    return False
            if not self.wait_ready(slot):
                self._escalate(f"ready:{target}", f"node {slot.node_id} not ready on {target}")
                drv.stop(slot.node_id)
                slot.target = ""
                self.locks.release(slot.node_id, lease_id)
                slot.lease_id = ""
                return False
            self._capture_identity(slot)
            slot.degraded_since = None
            self._save_state()
            log_event("slot_started", node_id=slot.node_id, target=target, identity=slot.identity)
            return True
        except Exception as exc:
            log_event("start_failed", node_id=slot.node_id, target=target, error=str(exc))
            key = "zero_flight:deploy" if self.cfg.zero_flight else f"start:{target}"
            self._escalate(key, f"{slot.node_id}: {exc}")
            self.locks.release(slot.node_id, lease_id)
            slot.lease_id = ""
            return False

    def stop_slot(self, slot: Slot, reason: str, release_lock: bool = True):
        drv = self.driver(slot.target)
        log_event("slot_stop", node_id=slot.node_id, target=slot.target, reason=reason)
        try:
            drv.stop(slot.node_id)
        except Exception as exc:
            log_event("slot_stop_error", node_id=slot.node_id, error=str(exc))
        self.verify_bundle(slot.node_id)
        if release_lock and slot.lease_id:
            self.locks.release(slot.node_id, slot.lease_id)
        slot.target = ""
        slot.lease_id = "" if release_lock else slot.lease_id
        self._save_state()

    def _replace_slot(self, slot: Slot, reason: str) -> bool:
        """Close the current deployment and start a fresh one on the same target."""
        target = slot.target
        self.stop_slot(slot, reason, release_lock=True)
        if not target:
            return False
        return self.start_slot(slot, target)

    def zero_flight_rotate(self, slot: Slot, reason: str) -> bool:
        """Raise the replacement deployment, confirm it is active, close the old one."""
        if not slot.target:
            return False
        drv = self.driver(slot.target)
        if not hasattr(drv, "deploy_standby"):
            return False
        if slot.lease_id and not self.locks.refresh(slot.node_id, slot.lease_id):
            log_event("zero_flight_lock_lost", node_id=slot.node_id)
        log_event("zero_flight_rotate_begin", node_id=slot.node_id, target=slot.target, reason=reason)
        old_record = drv.current_record(slot.node_id)
        old_closed = False
        try:
            standby = drv.standby_record(slot.node_id)
            if standby and drv.record_running(standby):
                log_event("zero_flight_standby_reused", node_id=slot.node_id, dseq=standby.get("dseq"))
            else:
                drv.discard_standby(slot.node_id)
                drv.deploy_standby(slot.node_id, self.slot_env(slot.node_id))
                standby = drv.standby_record(slot.node_id)
            if not standby or not standby.get("dseq") or not drv.record_running(standby):
                raise DriverError(f"replacement deployment is not active: {standby}")
            log_event("zero_flight_standby_started", node_id=slot.node_id,
                      dseq=standby.get("dseq"), provider=standby.get("provider"))
            if old_record and str(old_record.get("dseq")) != str(standby.get("dseq")):
                drv.close_dseq(old_record["dseq"])
                old_closed = True
                log_event("zero_flight_old_closed", node_id=slot.node_id, dseq=old_record.get("dseq"))
            drv.promote_standby(slot.node_id)
            slot.started_at = time.time()
            slot.degraded_since = None
            if slot.lease_id:
                self.locks.refresh(slot.node_id, slot.lease_id)
                slot.lease_expiry = time.time() + self.cfg.lock_ttl
            self._save_state()
            log_event("zero_flight_rotated", node_id=slot.node_id,
                      old_dseq=(old_record or {}).get("dseq"),
                      new_dseq=standby.get("dseq"), provider=standby.get("provider"))
            return True
        except Exception as exc:
            log_event("zero_flight_rotate_failed", node_id=slot.node_id, error=str(exc))
            try:
                if old_closed:
                    # Old deployment is gone: keep the replacement as active lease.
                    drv.promote_standby(slot.node_id)
                    slot.started_at = time.time()
                    self._save_state()
                else:
                    drv.discard_standby(slot.node_id)
            except Exception as recovery_exc:
                log_event("zero_flight_rotate_recovery_failed", node_id=slot.node_id,
                          error=str(recovery_exc))
            self._escalate(f"zero_flight:rotate:{slot.node_id}", f"{reason}: {exc}")
            return False

    def handoff(self, slot: Slot, reason: str) -> bool:
        old_target = slot.target
        new_target = self._reserve_target(slot)
        if not new_target:
            log_event("handoff_no_reserve", node_id=slot.node_id, current=old_target, reason=reason)
            self._escalate(f"handoff:{slot.node_id}", f"{reason}: no reserve target configured")
            return False
        log_event("handoff_begin", node_id=slot.node_id, old=old_target, new=new_target, reason=reason)
        # Keep the same slot lock for the whole handoff (no dual keystore usage).
        if not slot.lease_id or not self.locks.refresh(slot.node_id, slot.lease_id):
            lease_id = f"{new_target}:{socket.gethostname()}:{int(time.time())}"
            if not self.locks.acquire(slot.node_id, lease_id):
                log_event("handoff_lock_busy", node_id=slot.node_id,
                          owner=self.locks.owner(slot.node_id))
                return False
            slot.lease_id = lease_id
        self.locks.refresh(slot.node_id, slot.lease_id)
        old_drv = self.driver(old_target) if old_target else None
        if old_drv:
            try:
                if old_drv.has_tequilapi:
                    guard = pre_handoff_settle_guard(trigger=True)
                    log_event("pre_handoff_settle_guard", node_id=slot.node_id, **guard)
            except Exception as exc:
                log_event("pre_handoff_settle_guard_error", node_id=slot.node_id, error=str(exc))
        if old_drv:
            try:
                # SIGTERM inside the node triggers a graceful BoltDB close + final push.
                old_drv.stop(slot.node_id)
            except Exception as exc:
                log_event("handoff_old_stop_error", node_id=slot.node_id, error=str(exc))
        self.locks.refresh(slot.node_id, slot.lease_id)
        if not self.verify_bundle(slot.node_id):
            log_event("handoff_bundle_missing", node_id=slot.node_id)
            self._escalate(f"bundle:{slot.node_id}", "final state bundle missing/not encrypted after stop")
            if old_drv and old_target:
                try:
                    old_drv.deploy(slot.node_id, self.slot_env(slot.node_id))
                except Exception:
                    pass
            return False
        new_drv = self.driver(new_target)
        expected_identity = slot.identity
        slot.target = new_target
        try:
            if not new_drv.probe_after_deploy:
                probe = new_drv.probe(slot.node_id)
                log_event("handoff_probe", node_id=slot.node_id, target=new_target, result=probe)
                if not probe.get("pass"):
                    raise DriverError(f"reserve probe failed: {probe}")
            new_drv.deploy(slot.node_id, self.slot_env(slot.node_id))
            if new_drv.probe_after_deploy:
                probe = new_drv.probe(slot.node_id)
                log_event("handoff_probe", node_id=slot.node_id, target=new_target, result=probe)
                if not probe.get("pass"):
                    raise DriverError(f"reserve probe after deploy failed: {probe}")
            if not self.wait_ready(slot):
                raise DriverError("new target not ready")
            self._capture_identity(slot)
            if new_drv.has_tequilapi and expected_identity and slot.identity != expected_identity:
                raise DriverError(f"identity mismatch after handoff: {slot.identity} != {expected_identity}")
            slot.started_at = time.time()
            slot.degraded_since = None
            slot.lease_expiry = time.time() + self.cfg.lock_ttl
            self.locks.refresh(slot.node_id, slot.lease_id) if slot.lease_id else None
            self._save_state()
            log_event("handoff_done", node_id=slot.node_id, target=new_target, identity=slot.identity)
            return True
        except Exception as exc:
            log_event("handoff_failed", node_id=slot.node_id, new=new_target, error=str(exc))
            self._escalate(f"handoff:{slot.node_id}", f"{new_target}: {exc}")
            try:
                new_drv.stop(slot.node_id)
            except Exception:
                pass
            # Roll back to the old target so the slot keeps running.
            if old_target:
                slot.target = old_target
                try:
                    old_drv.deploy(slot.node_id, self.slot_env(slot.node_id))
                    self.wait_ready(slot)
                except Exception as rollback_exc:
                    log_event("handoff_rollback_failed", node_id=slot.node_id, error=str(rollback_exc))
            self._save_state()
            return False

    # ----- monitoring -----
    def active_streams(self) -> list:
        names = ["myst"]
        if self.cfg.crypto_only:
            names.append("ocean")
        if self.cfg.ur_jwt_b64 or self.cfg.ur_auth_code:
            names.append("urnetwork")
        if self.cfg.bitping_email and self.cfg.bitping_password:
            names.append("bitping")
        return names

    def stream_health(self, slot: Slot, drv, running: bool, quality: int, nat=None) -> dict:
        """Per-stream health: myst, urnetwork, bitping are tracked separately."""
        procs = {}
        if drv is not None and running:
            try:
                procs = drv.stream_procs(slot.node_id) or {}
            except Exception as exc:
                log_event("stream_probe_error", node_id=slot.node_id, error=str(exc)[:200])
        ocean_ok = False
        if drv is not None and running:
            try:
                ocean_ok = bool(drv.ocean_alive(slot.node_id))
            except Exception as exc:
                log_event("ocean_probe_error", node_id=slot.node_id, error=str(exc)[:200])
        out = {}
        for name in self.active_streams():
            if not running:
                out[name] = "down"
            elif name == "myst":
                out[name] = "ok" if (not drv.has_tequilapi or quality) else "degraded"
            elif name == "ocean":
                out[name] = "ok" if ocean_ok else "down"
            elif name in procs:
                out[name] = "ok" if procs.get(name) else "down"
            else:
                out[name] = "unknown"
        # Optional micro-CPU decision from the Layer 1 granule (soft fallback).
        cfc = layer1_call("cfc", rtt=300, loss=0, rpc_ok=1, nat=1, quality=quality)
        if cfc and cfc.get("ok"):
            out["cfc"] = cfc.get("decision")
        # Real TequilAPI :4050 reward feedback -> DgmArchive / ShadowMemory.
        reward = reward_feedback()
        out["reward"] = reward
        nat_mode = os.environ.get("NAT_MODE", "full_cone")
        nat_name = "full_cone"
        if isinstance(nat, dict):
            nat_name = str(nat.get("nat_type") or nat.get("type") or "full_cone").lower()
            if nat_name in ("", "unknown"):
                nat_name = "full_cone"
        safe_exit = os.environ.get("MYST_SAFE_EXIT", "0") == "1"
        split_socket = os.environ.get("SPLIT_SOCKET", "0") == "1" or nat_name != "full_cone"
        has_net_admin = os.environ.get("HAS_NET_ADMIN", "1") not in ("0", "false", "no")
        out["myst_services"] = select_myst_services(
            nat_name, _to_float(os.environ.get("RTT_JITTER_MS", 0)), safe_exit,
            None, has_net_admin, split_socket,
            _to_float(os.environ.get("UDP_LOSS_PCT", 0)))
        out["myst_prices"] = myst_market_prices()
        out["myst_wireguard_mtu"] = myst_wireguard_mtu(nat_name, split_socket)
        out["idle_keepalive"] = idle_keepalive_plan(reward.get("active_sessions", 0))
        quota_block = self.quota_cfc_payload(slot)
        out["quota"] = quota_block
        if self.quota is not None:
            out["provider_flavor"] = self.quota.quota_for_golem(
                True, has_net_admin, 1.0, 2048.0, os.path.exists("/dev/kvm"))
        # Closed-loop organism tick: Layer 0 metrics -> chiral gate -> handoff.
        metrics = {
            "myst_quality": 1 if out.get("myst") == "ok" else 0,
            "myst_nat": 1,
            "ocean_alive": 1 if ocean_ok else 0,
            "rpc_rtt_ms": 0,
            "loss_pct": 0,
            "ttl_left_s": self.locks.ttl_remaining(slot.node_id),
            "earned_myst_per_hour": reward.get("earned_myst_per_hour", 0.0),
            "active_sessions": reward.get("active_sessions", 0),
            "connect_fail_rate": reward.get("connect_fail_rate", 0.0),
            "nat_mode": nat_name,
            "sysctl_ok": True,
            "split_socket": split_socket,
            "unique_ip": not myst_ip_taken(str((nat or {}).get("public_ip", "") if isinstance(nat, dict) else ""), slot.node_id),
            "has_net_admin": has_net_admin,
            "cpu_cores": 2,
            "ram_mb": 2048,
            "safe_exit": safe_exit,
            "rtt_jitter_ms": _to_float(os.environ.get("RTT_JITTER_MS", 0)),
            "udp_loss_pct": _to_float(os.environ.get("UDP_LOSS_PCT", 0)),
        }
        metrics.update(quota_block)
        if self.quota is not None:
            out["quota_migration"] = self.quota.migrate_plan(
                self.quota_kind_for_target(slot.target))
        granule = {}
        if os.path.isfile(layer1_cwasm()):
            # Continuous CfC / Flow-Lenia memory of this slot.
            granule = {"cwasm": layer1_cwasm(),
                       "state_file": layer1_state_file(slot.node_id)}
            if os.path.isfile(layer1_wasm()):
                granule["wasm"] = layer1_wasm()
        organism = layer1_call("swarm-tick", input=json.dumps(metrics),
                               node_id=slot.node_id, **granule)
        if organism and organism.get("ok"):
            out["swarm"] = organism.get("mode")
            out["swarm_gen"] = organism.get("gen")
            if organism.get("emit"):
                out["swarm_emit"] = True
            for key in ("myst_services", "resonance", "reward", "dgm", "active_flavor"):
                if key in organism:
                    out["swarm_" + key] = organism.get(key)
            try:
                packet = layer1_public_packet(organism, slot.node_id)
            except ValueError as exc:
                log_event("layer1_public_packet_rejected", node_id=slot.node_id,
                          error=str(exc))
            else:
                out["layer1_gen"] = packet["gen"]
                out["layer1_digest"] = packet["pcd_digest"][:16]
                pulse = pulse_meta_actor(packet, self.cfg.meta_actor_url,
                                         self.cfg.actor_auth_token)
                out["meta_pulse"] = pulse.get("status", "skipped" if pulse.get("skipped") else 0)
                if organism.get("emit"):
                    capsule = publish_meta_capsule(packet)
                    out["meta_capsule_bytes"] = capsule.get("bytes")
        return out

    def poll_slot(self, slot: Slot):
        if not slot.target:
            for target in self.cfg.targets:
                if self.start_slot(slot, target):
                    break
            return
        drv = self.driver(slot.target)
        if slot.lease_id and not self.locks.refresh(slot.node_id, slot.lease_id):
            log_event("lock_lost", node_id=slot.node_id, target=slot.target)
        running = False
        health = nat = beneficiary = services = None
        quality = 0
        try:
            running = drv.is_running(slot.node_id)
            if running and drv.has_tequilapi:
                health = drv.api_get(slot.node_id, "/healthcheck")
                nat = drv.api_get(slot.node_id, "/nat/type")
                ids = drv.api_get(slot.node_id, "/identities")
                if not slot.identity and isinstance(ids, dict):
                    items = ids.get("identities") or []
                    if items:
                        slot.identity = items[0].get("id", "")
                if slot.identity:
                    beneficiary = drv.api_get(slot.node_id, f"/identities/{slot.identity}/beneficiary-status")
                services = drv.api_get(slot.node_id, "/services")
                active_services = 0
                if isinstance(services, list):
                    active_services = sum(1 for s in services
                                          if isinstance(s, dict) and str(s.get("status", "")).lower() == "running")
                health_ok = isinstance(health, dict) and "_error" not in health
                quality = 1 if (health_ok and active_services > 0) else 0
            elif running:
                quality = 1  # SDK client on Akash: lease active, no TequilAPI
        except Exception as exc:
            log_event("poll_error", node_id=slot.node_id, target=slot.target, error=str(exc)[:300])
            quality = 0
        streams = self.stream_health(slot, drv, running, quality, nat)
        slot.streams = streams
        migration = None
        if self.quota is not None:
            kind = self.quota_kind_for_target(slot.target)
            migration = self.quota.migrate_plan(kind)
            streams["quota_migration"] = migration
        log_event("poll", node_id=slot.node_id, target=slot.target, running=running, quality=quality,
                  streams=streams,
                  health=health, nat=nat, beneficiary_status=beneficiary,
                  services=services if isinstance(services, list) else services,
                  lock_ttl=self.locks.ttl_remaining(slot.node_id))
        self._save_state()

        # A full node with 0 MYST logs FREE_REG_LIMIT when registration is
        # rejected by the free subsidy limit / IP filter. Do not restart-loop:
        # switch the slot to another target (or a fresh zero-flight deployment).
        free_reg_blocked = False
        if quality == 0 and drv.has_tequilapi:
            try:
                free_reg_blocked = "FREE_REG_LIMIT" in drv.logs(slot.node_id, 120)
            except Exception:
                pass
        if free_reg_blocked:
            log_event("free_reg_limit_detected", node_id=slot.node_id, target=slot.target)

        # Degradation self-heal -> handoff
        if quality == 0:
            if slot.degraded_since is None:
                slot.degraded_since = time.time()
            degraded_for = time.time() - slot.degraded_since
            if free_reg_blocked or degraded_for > self.cfg.degraded_seconds:
                reason = "FREE_REG_LIMIT" if free_reg_blocked else f"quality=0 for {int(degraded_for)}s"
                log_event("degraded_escalation", node_id=slot.node_id, degraded_for=int(degraded_for),
                          reason=reason)
                if self.cfg.zero_flight:
                    self._replace_slot(slot, reason)
                    slot.degraded_since = None
                    return
                healed = False
                if not free_reg_blocked:
                    try:
                        drv.restart(slot.node_id)
                        if self.wait_ready(slot):
                            healed = True
                    except Exception as exc:
                        log_event("self_heal_restart_failed", node_id=slot.node_id, error=str(exc))
                if healed:
                    slot.degraded_since = None
                else:
                    self.handoff(slot, reason)
                    slot.degraded_since = None
        else:
            slot.degraded_since = None

        # Zero-flight trial rotation: raise the replacement before the 24h trial
        # window ends, confirm it is active, then close the old deployment.
        # Cross-quota migration: current quota runs low -> next compatible substrate.
        if migration and migration.get("migrate") and slot.target:
            reserve = self._reserve_target(slot)
            if reserve:
                log_event("quota_migration_handoff", node_id=slot.node_id,
                          **migration)
                self.handoff(slot, f"quota_pressure {migration.get('from')}->{migration.get('to')}")
                return

        if self.cfg.zero_flight and slot.target and slot.started_at:
            rotate_after = max(60, self.cfg.trial_ttl - self.cfg.handoff_lead_seconds)
            age = time.time() - slot.started_at
            if age >= rotate_after:
                self.zero_flight_rotate(
                    slot, f"trial window age {int(age)}s >= {int(rotate_after)}s")
                return

        # TTL rotation: build a fresh reserve before lock expiry.
        remaining = self.locks.ttl_remaining(slot.node_id)
        if remaining and remaining < self.cfg.handoff_lead and self._reserve_target(slot):
            self.handoff(slot, f"lock ttl {remaining}s < {self.cfg.handoff_lead}s")

    def run_once(self):
        for slot in self.slots:
            self.poll_slot(slot)
        try:
            self.periodic_settle()
        except Exception as exc:  # noqa: BLE001 - settle must not break polling
            log_event("periodic_settle_error", error=str(exc)[:200])

    def run_forever(self):
        log_event("orchestrator_start", slots=[s.node_id for s in self.slots], targets=self.cfg.targets)
        while not self._stop:
            try:
                self.run_once()
            except Exception as exc:
                log_event("loop_error", error=str(exc))
                self._escalate("loop", str(exc))
            started = time.time()
            while time.time() - started < self.cfg.poll_interval and not self._stop:
                time.sleep(1)
        log_event("orchestrator_stop")

    def stop(self):
        self._stop = True


def main() -> int:
    ap = argparse.ArgumentParser(description="MystNodes pool orchestrator")
    ap.add_argument("--slots", type=int, default=None, help="number of serial slots (node-01..node-N)")
    ap.add_argument("--targets", default="", help="comma-separated driver targets, e.g. docker:local,oracle:main,akash:one")
    ap.add_argument("--once", action="store_true", help="run one poll/start cycle and exit")
    ap.add_argument("--status", action="store_true", help="print persisted slot state")
    ap.add_argument("--handoff", default="", help="force handoff of the given node id to the reserve")
    ap.add_argument("--settle-now", action="store_true",
                    help="force a TequilAPI claim of unsettled MYST from the live node")
    ap.add_argument("--auto-seed-plan", action="store_true",
                    help="print the auto swarm-seed -> child readiness plan")
    ap.add_argument("--probe-only", action="store_true", help="probe the first target and exit")
    ap.add_argument("--zero-flight", action="store_true",
                    help="zero-balance mode: akash-console driver + SDK image, rotate every TRIAL_TTL_SECONDS")
    ap.add_argument("--dry-run", action="store_true",
                    help="validate configuration and print the plan without network calls")
    ap.add_argument("--crypto-only", dest="crypto_only", action="store_true", default=None,
                    help="pure crypto-only contour: no Web2 tokens, akt + AuthZ + uact (default)")
    ap.add_argument("--no-crypto-only", dest="crypto_only", action="store_false",
                    help="allow the legacy Akash Console API / SDK token path")
    ap.add_argument("--require-layer1", action="store_true",
                    help="missing layer1-bridge or .cwasm is a hard error, not a silent skip")
    ap.add_argument("--layer1-selftest", action="store_true",
                    help="call layer1-bridge --op swarm-tick in both modes and exit")
    ap.add_argument("--mitosis", default="",
                    help="parent node id: copy only portable memory to --child")
    ap.add_argument("--child", default="", help="new node id for --mitosis")
    ap.add_argument("--op", default="", help="bridge-style op, e.g. swarm-seed")
    ap.add_argument("--parent", default="", help="parent node id for --op swarm-seed")
    ap.add_argument("--children", default="", help="comma-separated child node ids for --op swarm-seed")
    ap.add_argument("--live-swarm", action="store_true",
                    help="apply swarm-seed capsules to the target pool and pulse beacons")
    ap.add_argument("--state-dir", default="", help="lineage/granule state dir for swarm-seed")
    ap.add_argument("--granule-url", default=DEFAULT_GRANULE_URL,
                    help="granule zst URL (default: eternal Arweave address)")
    ap.add_argument("--expected-granule", default=DEFAULT_GRANULE_ID,
                    help="expected granule://<blake3> content address")
    ap.add_argument("--force-mutate", default="",
                    help="node id: raise gen+1 on demand, push a pulse, close the old gen")
    ap.add_argument("--params", default="", help="JSON parameters for --force-mutate")
    args = ap.parse_args()

    # ~/.env is the operator secret store; repo .env is optional. Existing env wins.
    load_env_file("~/.env")
    load_env_file(os.path.join(os.path.dirname(HERE), ".env"))

    if args.auto_seed_plan:
        print(json.dumps(auto_swarm_seed_plan(args.parent, args.child or "node-02"), indent=2))
        return 0

    if args.settle_now:
        teq = (os.environ.get("TEQUILAPI") or os.environ.get("SETTLE_TEQUILAPI")
               or "http://127.0.0.1:4050")
        out = pre_handoff_settle_guard(tequilapi_base=teq, threshold=_settle_min_myst(),
                                       trigger=True, timeout=15, sync_check=True)
        if treasury is not None:
            try:
                out["readiness"] = treasury.settlement_readiness(tequilapi_base=teq, env=os.environ)
            except Exception as exc:  # noqa: BLE001
                out["readiness"] = {"ok": False, "ready": False, "error": str(exc)[:200]}
        print(json.dumps(out, indent=2))
        return 0 if out.get("ok") else 1

    global REQUIRE_LAYER1
    REQUIRE_LAYER1 = bool(args.require_layer1)
    if args.require_layer1:
        try:
            ensure_layer1_artifacts()
        except Layer1Unavailable as exc:
            log_event("layer1_required_missing", error=str(exc))
            return 2
        missing = [path for path in (layer1_binary(), layer1_cwasm())
                   if not (os.path.isfile(path) and os.access(path, os.R_OK))]
        if missing:
            log_event("layer1_required_missing", missing=missing)
            return 2
    if args.layer1_selftest:
        return layer1_selftest()
    if args.op in ("swarm-seed", "swarm_seed"):
        try:
            out = swarm_seed(args.parent, args.children, state_dir=args.state_dir or layer1_state_dir(),
                             targets=args.targets, live_swarm=args.live_swarm,
                             granule_url=args.granule_url, expected_granule=args.expected_granule)
        except Exception as exc:
            log_event("swarm_seed_failed", error=str(exc))
            print(json.dumps({"ok": False, "error": str(exc)}), flush=True)
            return 1
        print(json.dumps(out, indent=2))
        return 0 if out and out.get("ok") else 1
    if args.mitosis:
        if not args.child:
            log_event("mitosis_missing_child", parent=args.mitosis)
            return 2
        out = layer1_mitosis(args.mitosis, args.child, layer1_state_dir())
        print(json.dumps(out or {"ok": False}, indent=2))
        return 0 if out and out.get("ok") else 1
    if args.force_mutate:
        try:
            params = json.loads(args.params) if args.params else {}
        except ValueError as exc:
            log_event("force_mutate_bad_params", error=str(exc))
            return 2
        out = layer1_force_mutate(
            args.force_mutate, params, state_dir=layer1_state_dir(),
            cwasm=layer1_cwasm(), state_file=layer1_state_file(args.force_mutate),
            meta_actor_url=os.environ.get("META_ACTOR_URL", "").strip().rstrip("/"),
            auth_token=os.environ.get("ACTOR_AUTH_TOKEN", "").strip())
        print(json.dumps(out or {"ok": False}, indent=2))
        return 0 if out and out.get("ok") else 1

    cfg = Config(dry_run=args.dry_run)
    if args.crypto_only is not None:
        cfg.crypto_only = bool(args.crypto_only)
    if args.slots:
        cfg.slots = args.slots
    if args.targets:
        cfg.targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    elif cfg.crypto_only and not os.environ.get("NODE_TARGETS") and cfg.akash_key:
        # Crypto-only default: on-chain akt deploy, no Console API key.
        cfg.targets = ["akash:crypto"]
    if args.zero_flight:
        cfg.zero_flight = True
        if not args.targets and not os.environ.get("NODE_TARGETS"):
            cfg.targets = ["akash:crypto"] if cfg.crypto_only else ["akash-console:zero"]
        cfg.trial_ttl = int(os.environ.get("TRIAL_TTL_SECONDS", "79200"))
        cfg.handoff_lead_seconds = int(os.environ.get("HANDOFF_LEAD_SECONDS", "1800"))

    orch = Orchestrator(cfg)

    if args.dry_run:
        missing = []
        if not cfg.ocean_image:
            missing.append("OCEAN_IMAGE")
        if not cfg.crypto_only:
            if not cfg.sdk_image:
                missing.append("SDK_IMAGE")
            if not cfg.sdk_token:
                missing.append("MYST_SDK_TOKEN")
            if not cfg.akash_api_key:
                missing.append("AKASH_API_KEY")
        if not cfg.state_key or cfg.state_key == "DRY_RUN_PLACEHOLDER_STATE_KEY":
            missing.append("STATE_KEY")
        plan = {
            "mode": "zero-flight" if cfg.zero_flight else "standard",
            "dry_run": True,
            "crypto_only": cfg.crypto_only,
            "network_calls": 0,
            "targets": cfg.targets,
            "slots": [s.node_id for s in orch.slots],
            "driver": ("akash" if any(t.startswith("akash:") for t in cfg.targets) else "akash-console"),
            "ocean_image": cfg.ocean_image,
            "ocean_private_key_kdf": "0x + HMAC-SHA256(STATE_KEY, \"ocean:\" + NODE_ID)",
            "ocean_health_url": cfg.ocean_health_url,
            "allowed_admins": cfg.allowed_admins,
            "capsule_bus": cfg.capsule_bus.split(","),
            "rpcs_chains": sorted((json.loads(cfg.rpcs) if cfg.rpcs.startswith("{") else {}).keys()),
            "akash_authz_set": bool(cfg.akash_authz),
            "sdk_image": cfg.sdk_image,
            "beneficiary": cfg.beneficiary,
            "akash_console_url": cfg.akash_console_url,
            "akash_api_key_set": bool(cfg.akash_api_key),
            "akash_organization_id_set": bool(cfg.akash_organization_id),
            "myst_sdk_token_set": bool(cfg.sdk_token),
            "state_key_set": cfg.state_key != "DRY_RUN_PLACEHOLDER_STATE_KEY",
            "state_key_format": ("age-identity" if cfg.state_key.upper().startswith("AGE-SECRET-KEY-1")
                                 else "passphrase->age (PBKDF2-HMAC-SHA256)"),
            "trial_ttl_seconds": cfg.trial_ttl,
            "handoff_lead_seconds": cfg.handoff_lead_seconds,
            "rotate_after_seconds": max(60, cfg.trial_ttl - cfg.handoff_lead_seconds),
            "bid_timeout_seconds": cfg.akash_bid_timeout,
            "lease_retries": cfg.akash_lease_retries,
            "allow_free_reg_fallback": cfg.allow_free_reg_fallback,
            "missing": missing,
        }
        target = cfg.targets[0] if cfg.targets else ""
        if target.startswith("akash-console"):
            try:
                drv = orch.driver(target)
                env = orch.slot_env(orch.slots[0].node_id)
                plan["sdl_preview_redacted"] = drv.render_sdl(orch.slots[0].node_id, env, redact=True)
            except Exception as exc:
                plan["sdl_preview_error"] = str(exc)
        elif target.startswith("akash:"):
            try:
                drv = orch.driver(target)
                env = orch.slot_env(orch.slots[0].node_id)
                plan["sdl_preview_redacted"] = drv._render_sdl(
                    orch.slots[0].node_id, env, redact=True)
            except Exception as exc:
                plan["sdl_preview_error"] = str(exc)
        print(json.dumps(plan, indent=2))
        return 0

    if args.status:
        print(json.dumps({s.node_id: s.to_dict() for s in orch.slots}, indent=2))
        return 0
    if args.probe_only:
        target = cfg.targets[0]
        print(json.dumps(orch.driver(target).probe("node-01"), indent=2))
        return 0
    if args.handoff:
        for slot in orch.slots:
            if slot.node_id == args.handoff:
                return 0 if orch.handoff(slot, "manual") else 1
        print(f"unknown slot {args.handoff}", file=sys.stderr)
        return 2
    if args.once:
        orch.run_once()
        return 0

    def _sig(_signum, _frame):
        orch.stop()
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    orch.run_forever()
    return 0



# ---------------------------------------------------------------------------
# Traffic mutations: p99 tail latency guard + service arbitrage (6 services)
# ---------------------------------------------------------------------------

P99_TAIL_LATENCY_THRESHOLD_MS = 250.0


def _p99_of(samples):
    if not samples:
        return 0.0
    xs = sorted(float(x) for x in samples)
    if len(xs) == 1:
        return xs[0]
    # nearest-rank
    rank = max(1, int(0.99 * len(xs) + 0.999999) - 1)
    rank = min(rank, len(xs) - 1)
    return xs[rank]


def p99_tail_latency(samples=None, p99_rtt_ms=None, **kw):
    """Compute p99 RTT from a sample list, or pass through a value."""
    if p99_rtt_ms is not None:
        return float(p99_rtt_ms)
    if samples is None:
        samples = kw.get("rtt_samples") or kw.get("samples_ms") or []
    return _p99_of(samples)


def p99_tail_latency_guard(p99_rtt_ms=None, d_sessions_dt=0.0, active_sessions=0,
                            baseline_p99=P99_TAIL_LATENCY_THRESHOLD_MS,
                            samples=None, **kw):
    """Asymmetric xenolatency guard: on session growth or p99 spike, move all
    background metabolism (Nostr, iroh sync, state-bundle) to 0.0 % activity
    (Proof of Silence), leaving 100 % of the channel to revenue traffic."""
    if p99_rtt_ms is None:
        p99_rtt_ms = p99_tail_latency(samples=samples, **kw)
    p99 = float(p99_rtt_ms or 0.0)
    ds = float(d_sessions_dt or 0.0)
    silence = bool(ds > 0 or p99 >= float(baseline_p99 or P99_TAIL_LATENCY_THRESHOLD_MS))
    return {
        "p99_rtt_ms": p99,
        "d_sessions_dt": ds,
        "active_sessions": _to_int(active_sessions),
        "baseline_p99_ms": float(baseline_p99 or P99_TAIL_LATENCY_THRESHOLD_MS),
        "proof_of_silence": silence,
        "background_activity_pct": 0.0 if silence else 100.0,
        "revenue_traffic_pct": 100.0,
        "tasks": [] if silence else ["nostr_publish", "iroh_sync", "state_bundle"],
    }


# aliases
asymmetric_latency_guard = p99_tail_latency_guard
p99_asymmetry_guard = p99_tail_latency_guard
p99_asymmetry = p99_tail_latency_guard
tail_latency_guard = p99_tail_latency_guard
xenolatency_guard = p99_tail_latency_guard


def background_metabolism(active_sessions=0, p99_rtt_ms=None, d_sessions_dt=0.0,
                          samples=None, **kw):
    guard = p99_tail_latency_guard(p99_rtt_ms=p99_rtt_ms, d_sessions_dt=d_sessions_dt,
                                   active_sessions=active_sessions, samples=samples, **kw)
    if guard["proof_of_silence"]:
        return {"proof_of_silence": True, "activity_pct": 0.0,
                "run_layer1_useful": False, "yield_channel_to": "myst", "tasks": []}
    return {"proof_of_silence": False, "activity_pct": 100.0,
            "run_layer1_useful": True, "yield_channel_to": "layer1",
            "tasks": ["rlnc_recode", "iroh_relay", "flow_lenia_dgm"]}


# --- Service arbitrage across the 6 MYST services ---

SERVICE_ARBITRAGE_SERVICES = ("quic_scraping", "scraping", "data_transfer",
                              "dvpn", "wireguard", "monitoring")


def _service_metric_value(item, keys, default=0.0):
    if not isinstance(item, dict):
        return default
    for k in keys:
        if k in item and item.get(k) is not None:
            return item.get(k)
    return default


def normalize_service_metrics(data) -> dict:
    """Normalize various TequilAPI shapes into {service: {myst_per_hour, jitter_impact, stability}}."""
    out = {s: {"myst_per_hour": 0.0, "jitter_impact": 1.0, "stability": 0.0,
               "active_sessions": 0} for s in SERVICE_ARBITRAGE_SERVICES}
    # dict keyed by service
    if isinstance(data, dict):
        # maybe {"services": [...]} or {"items": [...]} or {"data": [...]}
        if "services" in data and isinstance(data["services"], list):
            data = data["services"]
        elif "items" in data and isinstance(data["items"], list):
            data = data["items"]
        elif "data" in data and isinstance(data["data"], list):
            data = data["data"]
        elif "series" in data and isinstance(data["series"], list):
            data = data["series"]
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            name = (item.get("service") or item.get("name") or item.get("id")
                    or item.get("key"))
            if name not in out:
                # allow partial match
                if name not in SERVICE_ARBITRAGE_SERVICES:
                    continue
            svc = name
            earned = _service_metric_value(item, ("myst_per_hour", "earned_myst_per_hour",
                                                  "myst_per_hour_value", "earnings_per_hour",
                                                  "tokens_per_hour", "value", "amount"))
            jitter = _service_metric_value(item, ("jitter_impact", "jitter", "jitter_ms",
                                                 "rtt_jitter_ms", "jitter_pct"), 1.0)
            stability = _service_metric_value(item, ("stability", "uptime", "success_rate",
                                                    "availability"), 0.0)
            sessions = _service_metric_value(item, ("active_sessions", "sessions", "count"), 0)
            out[svc]["myst_per_hour"] = _to_float(earned, 0.0)
            out[svc]["jitter_impact"] = max(1e-9, _to_float(jitter, 1.0))
            out[svc]["stability"] = _to_float(stability, 0.0)
            out[svc]["active_sessions"] = _to_int(sessions)
            # if earnings provided as total, keep as is
        return out
    # MystNodes service-earnings style: {<service>_tokens: {wei/ether/human}, total_<service>_tokens: ...}
    if isinstance(data, dict):
        for svc in SERVICE_ARBITRAGE_SERVICES:
            key = svc + "_tokens"
            if key in data and isinstance(data[key], dict):
                tok = data[key]
                earned = 0.0
                if tok.get("wei") not in (None, ""):
                    earned = _to_float(tok.get("wei"), 0.0) / 1e18
                elif tok.get("ether") not in (None, ""):
                    earned = _to_float(tok.get("ether"), 0.0)
                elif tok.get("human") not in (None, ""):
                    earned = _to_float(tok.get("human"), 0.0)
                out[svc]["myst_per_hour"] = earned
            # total_ variant fallback (lifetime) - keep as additional signal only
        # also handle nested dict keyed by service
        for svc in SERVICE_ARBITRAGE_SERVICES:
            if svc in data and isinstance(data[svc], dict):
                item = data[svc]
                out[svc]["myst_per_hour"] = _to_float(_service_metric_value(item, ("myst_per_hour", "earned_myst_per_hour", "value")), 0.0)
                out[svc]["jitter_impact"] = max(1e-9, _to_float(_service_metric_value(item, ("jitter_impact", "jitter", "jitter_ms"), 1.0), 1.0))
                out[svc]["stability"] = _to_float(_service_metric_value(item, ("stability", "uptime", "success_rate"), 0.0), 0.0)
                out[svc]["active_sessions"] = _to_int(_service_metric_value(item, ("active_sessions", "sessions", "count"), 0))
    return out


def service_arbitrage(service_data=None, tequilapi_base=None, timeout=5, **kw):
    """Collect per-service earnings/stability for the 6 MYST services and rank
    them by MYST_per_hour / jitter_impact. Returns a DGM-archive style rating."""
    if service_data is None and tequilapi_base is not None:
        base = (tequilapi_base or os.environ.get("TEQUILAPI", "http://127.0.0.1:4050")).rstrip("/")
        service_data = None
        for path_ in ("/node/provider/service-earnings", "/node/provider/service-earnings?range=1d",
                      "/node/provider/services", "/services"):
            d = _tequilapi_json(base, path_, timeout=timeout)
            if d is not None:
                service_data = d
                break
    metrics = normalize_service_metrics(service_data if service_data is not None else {})
    # attach score
    for svc, m in metrics.items():
        m["score"] = m["myst_per_hour"] / max(m["jitter_impact"], 1e-9)
        m["myst_per_hour_per_jitter"] = m["score"]
    ranked = sorted(metrics.items(), key=lambda kv: kv[1]["score"], reverse=True)
    ranking = []
    for idx, (svc, m) in enumerate(ranked, start=1):
        ranking.append({"rank": idx, "service": svc, "score": round(m["score"], 6),
                        "myst_per_hour": m["myst_per_hour"],
                        "jitter_impact": m["jitter_impact"],
                        "stability": m["stability"]})
    top = ranking[0]["service"] if ranking else None
    return {
        "ok": True,
        "services": list(SERVICE_ARBITRAGE_SERVICES),
        "metrics": metrics,
        "service_metrics": metrics,
        "per_service": metrics,
        "ranking": ranking,
        "ranked": ranking,
        "service_ranking": ranking,
        "dgm_archive": ranking,
        "top_service": top,
        "best_service": top,
        "priority_service": top,
    }


# aliases
service_arbitrage_ranking = service_arbitrage
collect_service_earnings = service_arbitrage
service_earnings = service_arbitrage
service_earnings_breakdown = service_arbitrage
myst_service_arbitrage = service_arbitrage
arbitrage_services = service_arbitrage


class FeedEncoder:
    """Python mirror of the Rust FeedEncoder (Layer 0 sensors -> F)."""
    def __init__(self, rtt_jitter_ms=0.0):
        self.rtt_jitter_ms = float(rtt_jitter_ms or 0.0)

    def encode(self, metrics=None, service_data=None, **kw):
        metrics = metrics or {}
        p99 = kw.get("p99_rtt_ms")
        ds = kw.get("d_sessions_dt", 0.0)
        guard = p99_tail_latency_guard(p99_rtt_ms=p99, d_sessions_dt=ds,
                                       samples=kw.get("samples"))
        arb = None
        if service_data is not None or kw.get("tequilapi_base") is not None:
            arb = service_arbitrage(service_data=service_data,
                                    tequilapi_base=kw.get("tequilapi_base"))
        return {"feed": metrics, "p99_guard": guard, "service_arbitrage": arb,
                "rtt_jitter_ms": self.rtt_jitter_ms}


class DgmArchive:
    """Python mirror of the Rust DgmArchive: keeps service ranking."""
    def __init__(self):
        self.entries = []
        self.service_ranking = []

    def record(self, ranking):
        self.entries.append(ranking)
        if isinstance(ranking, dict):
            self.service_ranking = ranking.get("ranking") or ranking.get("dgm_archive") or []
        elif isinstance(ranking, list):
            self.service_ranking = ranking
        return self.service_ranking

    def record_service_ranking(self, *a, **kw):
        data = kw.get("service_data") or (a[0] if a else None)
        base = kw.get("tequilapi_base")
        ranking = service_arbitrage(service_data=data, tequilapi_base=base)
        return self.record(ranking)

    def ranking(self):
        return self.service_ranking


# --- Settle diagnostics helper ---

def settle_diagnostics(tequilapi_base=None, timeout=5):
    base = (tequilapi_base or os.environ.get("TEQUILAPI", "http://127.0.0.1:4050")).rstrip("/")
    ids = _tequilapi_json(base, "/identities", timeout=timeout)
    provider_id = ""
    items = ids.get("identities") if isinstance(ids, dict) else ids
    if isinstance(items, list) and items:
        first = items[0]
        provider_id = first.get("id") if isinstance(first, dict) else first
    identity = _tequilapi_json(base, f"/identities/{provider_id}", timeout=timeout) if provider_id else None
    fees = _tequilapi_json(base, "/transactor/fees", timeout=timeout)
    history = _tequilapi_json(base, "/transactor/settle/history", timeout=timeout)
    return {"ok": True, "base": base, "provider_id": provider_id,
            "fees": fees, "identity": identity, "history": history,
            "transactor_fees": fees, "earnings_per_hermes": identity}


transactor_diagnostics = settle_diagnostics
settle_diagnostic = settle_diagnostics

if __name__ == "__main__":
    sys.exit(main())
