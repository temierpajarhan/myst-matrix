#!/usr/bin/env python3
"""QuotaNavigator: cross-quota roaming between DIFFERENT platforms.

One registry (`QuotaPool`) holds the live "breathing room" of every quota:
akash, oracle_free, phala_cvm, cloudflare_do, arweave_turbo, icp_canister,
skale_sfuel and p2p_swarm.  The navigator exports a single `quota_pressure`
value for the CfC oscillator and, when the current quota runs low, picks the
next compatible substrate by

    score = quota_headroom * expected_myst_yield * subnet_cleanliness

and returns the migration plan (state-bundle.age + cfc_state.bin + myst.db over
umbral-pre + rlnc + iroh).  It can also mirror the registry into the MetaActor
SQLite database.
"""
import json
import os
import sqlite3

QUOTA_KINDS = (
    "akash",
    "oracle_free",
    "phala_cvm",
    "cloudflare_do",
    "arweave_turbo",
    "icp_canister",
    "skale_sfuel",
    "p2p_swarm",
    "golem_provider",
    "nosana",
    "hyperbolic",
    "io_net",
)

# What travels to the next substrate before the old container is closed.
CARRY_FILES = ("state-bundle.age", "cfc_state.bin", "myst.db")
CARRY_TRANSPORT = ("umbral-pre", "rlnc", "iroh")

# Default limits of the legally usable/free/decentralized quotas.
DEFAULT_LIMITS = {
    "akash": {"limit": 24 * 3600.0, "unit": "trial_seconds"},
    "oracle_free": {"limit": 10.0 * 1024.0, "unit": "traffic_gib_per_month"},
    "phala_cvm": {"limit": 20.0, "unit": "trial_credits_usd"},
    "cloudflare_do": {"limit": 100_000.0, "unit": "requests_per_day"},
    "arweave_turbo": {"limit": 100.0, "unit": "kib_per_chunk"},
    "icp_canister": {"limit": 1_000_000_000_000.0, "unit": "cycles"},
    "skale_sfuel": {"limit": 1.0, "unit": "sfuel_anchor"},
    "p2p_swarm": {"limit": 16.0, "unit": "authorized_slots"},
    "golem_provider": {"limit": 24.0, "unit": "provider_hours"},
    "nosana": {"limit": 100.0, "unit": "gpu_hours"},
    "hyperbolic": {"limit": 50.0, "unit": "gpu_hours"},
    "io_net": {"limit": 200.0, "unit": "gpu_hours"},
}

# Expected MYST yield of one substrate (normalized 0..1).
DEFAULT_YIELD = {
    "akash": 0.85,
    "phala_cvm": 0.95,
    "oracle_free": 0.90,
    "cloudflare_do": 0.35,
    "arweave_turbo": 0.10,
    "icp_canister": 0.15,
    "skale_sfuel": 0.10,
    "p2p_swarm": 0.70,
    "golem_provider": 0.60,
    "nosana": 0.75,
    "hyperbolic": 0.80,
    "io_net": 0.70,
}

# Cleanliness of the subnet for Myst Quality Oracle (1.0 = clean).
DEFAULT_CLEANLINESS = {
    "akash": 0.90,
    "phala_cvm": 0.92,
    "oracle_free": 0.90,
    "cloudflare_do": 0.55,
    "arweave_turbo": 0.95,
    "icp_canister": 0.95,
    "skale_sfuel": 0.95,
    "p2p_swarm": 0.80,
    "golem_provider": 0.95,
    "nosana": 0.88,
    "hyperbolic": 0.85,
    "io_net": 0.82,
}

# Substrates that can host the full Myst node (key -> flavor).
SUBSTRATE_FLAVOR = {
    "akash": "WireGuard",
    "oracle_free": "WireGuard",
    "phala_cvm": "TEE-CVM",
    "cloudflare_do": "IrohRelay",
    "arweave_turbo": "IrohRelay",
    "icp_canister": "IrohRelay",
    "skale_sfuel": "IrohRelay",
    "p2p_swarm": "IrohRelay",
    "golem_provider": "GolemProvider",
}

# Target mapping for the orchestrator driver of each quota kind.
QUOTA_TARGET = {
    "akash": "akash:crypto",
    "oracle_free": "oracle:main",
    "phala_cvm": "phala:cvm",
    "p2p_swarm": "docker:local",
    "golem_provider": "golem:provider",
    "nosana": "nosana:solana",
    "hyperbolic": "hyperbolic:api",
    "io_net": "io_net:cluster",
}


DEFAULT_GRANULE_URL = "https://arweave.net/P9peU6bKxduGQEyfjKbVqBs3N6HDp8Ep_5CwI6rBoo4"

# Free crypto contour quotas that seed-pole links into every serial run.
FREE_CONTOUR_KINDS = ("arweave", "nostr", "iroh", "workerd_celld", "blossom", "ipns")
FREE_CONTOUR_LIMITS = {
    "arweave": {"limit": 100.0, "unit": "writes_per_day"},
    "nostr": {"limit": 8.0, "unit": "publish_slots"},
    "iroh": {"limit": 16.0, "unit": "gossip_topics"},
    "workerd_celld": {"limit": 100000.0, "unit": "requests_per_day"},
    "blossom": {"limit": 50.0, "unit": "uploads_per_day"},
    "ipns": {"limit": 10.0, "unit": "publishes_per_day"},
}
FREE_CONTOUR_YIELD = {"arweave": 0.25, "nostr": 0.55, "iroh": 0.85, "workerd_celld": 0.40, "blossom": 0.50, "ipns": 0.60}
FREE_CONTOUR_CLEANLINESS = {"arweave": 0.95, "nostr": 0.90, "iroh": 0.90, "workerd_celld": 0.85, "blossom": 0.90, "ipns": 0.95}
FREE_CONTOUR_TARGET = {
    "arweave": "arweave:turbo",
    "nostr": "nostr:relay",
    "iroh": "iroh:gossip",
    "workerd_celld": "workerd:local",
    "blossom": "blossom:primal",
    "ipns": "ipns:local",
}
# Automatic spill: when usage of the current free quota is above 95 %.
SPILL_THRESHOLD = 0.95
FREE_SEED_ORDER = (
    "p2p_swarm", "golem_provider", "oracle_free", "akash", "phala_cvm",
    "cloudflare_do", "arweave", "nostr", "iroh", "workerd_celld",
    "blossom", "ipns", "arweave_turbo", "icp_canister", "skale_sfuel",
)


class QuotaPool:
    """One quota: remaining / limit / metadata, headroom in 0..1."""

    def __init__(self, kind, remaining, limit, unit="", **meta):
        self.kind = kind
        self.remaining = max(0.0, float(remaining))
        self.limit = max(1e-9, float(limit))
        self.unit = unit or DEFAULT_LIMITS.get(kind, {}).get("unit", "units")
        self.meta = dict(meta)

    @property
    def headroom(self) -> float:
        return max(0.0, min(1.0, self.remaining / self.limit))

    @property
    def active(self) -> bool:
        return bool(self.meta.get("active", True)) and self.remaining > 0.0

    def to_dict(self) -> dict:
        return {"kind": self.kind, "remaining": self.remaining, "limit": self.limit,
                "unit": self.unit, "headroom": round(self.headroom, 6),
                "active": self.active, "meta": self.meta}


def oracle_activity_ok(busy_pct_7d: float, limit: float = 20.0) -> bool:
    """Oracle Always Free reclaims idle VMs with <20 % activity in 7 days."""
    return float(busy_pct_7d) >= float(limit)


def default_navigator(env=None) -> "QuotaNavigator":
    env = env if env is not None else os.environ
    nav = QuotaNavigator()
    nav.register("akash", float(env.get("AKASH_QUOTA_SECONDS", 6 * 3600)),
                 DEFAULT_LIMITS["akash"]["limit"])
    nav.register("oracle_free", float(env.get("ORACLE_QUOTA_GIB", 8000)),
                 DEFAULT_LIMITS["oracle_free"]["limit"],
                 busy_pct_7d=float(env.get("ORACLE_BUSY_PCT_7D", 35)))
    nav.register("phala_cvm", float(env.get("PHALA_QUOTA_USD", 20)),
                 DEFAULT_LIMITS["phala_cvm"]["limit"],
                 tdx_attestation=env.get("PHALA_TDX", "1") in ("1", "true", "yes"))
    nav.register("cloudflare_do", float(env.get("CLOUDFLARE_REQUESTS_LEFT", 100000)),
                 DEFAULT_LIMITS["cloudflare_do"]["limit"], hibernation=True)
    nav.register("arweave_turbo", DEFAULT_LIMITS["arweave_turbo"]["limit"],
                 DEFAULT_LIMITS["arweave_turbo"]["limit"])
    nav.register("icp_canister", float(env.get("ICP_CYCLES_LEFT", 5e11)),
                 DEFAULT_LIMITS["icp_canister"]["limit"])
    nav.register("skale_sfuel", 1.0, 1.0)
    nav.register("p2p_swarm", float(env.get("P2P_FREE_SLOTS", 3)), 16.0)
    nav.register("golem_provider", float(env.get("GOLEM_QUOTA_HOURS", 4)), 24.0,
                 runtime=env.get("GOLEM_RUNTIME", "wasmtime"),
                 payout="0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5",
                 collateral=False)
    # Optional GPU-market pools are opt-in: register them only when the
    # operator provides credentials/quota for them. This keeps the legacy
    # 9-pool default registry intact for callers without those keys.
    if env.get("NOSANA_API_KEY"):
        nav.register("nosana", float(env.get("NOSANA_GPU_HOURS", 100)),
                     DEFAULT_LIMITS["nosana"]["limit"], chain="solana")
    if env.get("HYPERBOLIC_API_KEY"):
        nav.register("hyperbolic", float(env.get("HYPERBOLIC_GPU_HOURS", 50)),
                     DEFAULT_LIMITS["hyperbolic"]["limit"])
    if env.get("IO_NET_API_KEY"):
        nav.register("io_net", float(env.get("IO_NET_GPU_HOURS", 200)),
                     DEFAULT_LIMITS["io_net"]["limit"])
    return nav


def free_quota_navigator(env=None) -> "QuotaNavigator":
    """default_navigator + current free crypto contour quotas (Arweave, Nostr,
    Iroh, workerd/celld).  Keeps the 9 legacy rows of default_navigator intact."""
    env = env if env is not None else os.environ
    nav = default_navigator(env)
    nav.register("arweave", float(env.get("ARWEAVE_WRITES_LEFT", 100)),
                 FREE_CONTOUR_LIMITS["arweave"]["limit"],
                 arweave_url=DEFAULT_GRANULE_URL, gateway_live=True)
    nav.register("nostr", float(env.get("NOSTR_PUBLISH_LEFT", 8)),
                 FREE_CONTOUR_LIMITS["nostr"]["limit"],
                 relays=env.get("NOSTR_RELAYS", "wss://nos.lol,wss://primal.net,wss://offchain.pub"))
    nav.register("iroh", float(env.get("IROH_TOPICS_LEFT", 16)),
                 FREE_CONTOUR_LIMITS["iroh"]["limit"],
                 preset="N0", quic_udp=True)
    nav.register("workerd_celld", float(env.get("WORKERD_REQUESTS_LEFT", 100000)),
                 FREE_CONTOUR_LIMITS["workerd_celld"]["limit"],
                 runtime="workerd", canister="celld")
    nav.register("blossom", float(env.get("BLOSSOM_UPLOADS_LEFT", 50)),
                 FREE_CONTOUR_LIMITS["blossom"]["limit"],
                 servers=env.get("BLOSSOM_SERVERS", "https://blossom.primal.net"))
    nav.register("ipns", float(env.get("IPNS_PUBLISHES_LEFT", 10)),
                 FREE_CONTOUR_LIMITS["ipns"]["limit"],
                 name=env.get("IPNS_NAME", ""))
    current = env.get("QUOTA_CURRENT", "p2p_swarm")
    if current in nav.pools:
        nav.current = current
    return nav


class QuotaNavigator:
    def __init__(self, pools=None):
        self.pools = {}
        for pool in (pools or []):
            self.pools[pool.kind] = pool
        self.current = None

    # ----- registry -----
    def register(self, kind: str, remaining: float, limit: float = None,
                 current: bool = False, **meta) -> QuotaPool:
        limit = limit if limit is not None else DEFAULT_LIMITS.get(kind, {}).get("limit", 1.0)
        pool = QuotaPool(kind, remaining, limit,
                         unit=DEFAULT_LIMITS.get(kind, {}).get("unit", "units"), **meta)
        self.pools[kind] = pool
        if current:
            self.current = kind
        return pool

    def update(self, kind: str, remaining: float, **meta) -> QuotaPool:
        if kind in self.pools:
            pool = self.pools[kind]
            pool.remaining = max(0.0, float(remaining))
            pool.meta.update(meta)
            return pool
        return self.register(kind, remaining, **meta)

    def set_current(self, kind: str) -> None:
        if kind not in self.pools:
            raise KeyError(f"unknown quota kind {kind!r}")
        self.current = kind

    def pool(self, kind: str):
        return self.pools.get(kind)

    def headroom(self, kind: str) -> float:
        pool = self.pools.get(kind)
        return pool.headroom if pool else 0.0

    # ----- pressure for the CfC oscillator -----
    def quota_pressure(self, kind: str = None) -> float:
        """Headroom of the current quota window, clamped to 0..1."""
        kind = kind or self.current
        if not kind:
            active = [p for p in self.pools.values() if p.active]
            if not active:
                return 0.0
            return min(p.headroom for p in active)
        return self.headroom(kind)

    def total_headroom(self) -> float:
        active = [p for p in self.pools.values() if p.active]
        if not active:
            return 0.0
        return sum(p.headroom for p in active) / len(active)

    def cfc_payload(self, kind: str = None) -> dict:
        """The block the orchestrator merges into the swarm-tick metrics."""
        kind = kind or self.current
        return {
            "quota_pressure": round(self.quota_pressure(kind), 6),
            "quota_total_headroom": round(self.total_headroom(), 6),
            "quota_current": kind or "",
            "quota_pools": {p.kind: round(p.headroom, 6) for p in self.pools.values()},
            "oracle_activity_ok": oracle_activity_ok(
                self.pools["oracle_free"].meta.get("busy_pct_7d", 0)
                if "oracle_free" in self.pools else 0),
        }

    # ----- cross-quota scoring and migration -----
    def score(self, kind: str, expected_yield: float = None,
              cleanliness: float = None) -> float:
        headroom = self.headroom(kind)
        y = DEFAULT_YIELD.get(kind, 0.5) if expected_yield is None else float(expected_yield)
        c = DEFAULT_CLEANLINESS.get(kind, 0.8) if cleanliness is None else float(cleanliness)
        return round(headroom * max(0.0, y) * max(0.0, min(1.0, c)), 6)

    def candidates(self, exclude=()):
        exclude = set(exclude or ())
        if self.current and self.current not in exclude:
            exclude.add(self.current)
        out = []
        for kind, pool in self.pools.items():
            if kind in exclude or not pool.active:
                continue
            if kind not in QUOTA_TARGET and kind not in DEFAULT_YIELD:
                continue
            # Rooms that cannot host a node are not migration targets.
            if kind in ("arweave_turbo", "cloudflare_do", "icp_canister", "skale_sfuel"):
                continue
            if kind == "oracle_free" and not oracle_activity_ok(
                    pool.meta.get("busy_pct_7d", 35)):
                pool.meta["idle_warning"] = True
            out.append((kind, self.score(kind), pool.headroom))
        out.sort(key=lambda item: item[1], reverse=True)
        return out

    def should_migrate(self, kind: str = None, threshold: float = 0.30,
                       min_yield: float = None) -> bool:
        kind = kind or self.current
        if kind is None:
            return False
        low_quota = self.quota_pressure(kind) < float(threshold)
        low_yield = min_yield is not None and (
            self.score(kind, expected_yield=min_yield) < float(threshold))
        return low_quota or low_yield

    def migrate_plan(self, current: str = None, threshold: float = 0.30,
                     min_yield: float = None, exclude=()) -> dict:
        current = current or self.current
        if not self.should_migrate(current, threshold, min_yield):
            return {"migrate": False, "from": current,
                    "quota_pressure": round(self.quota_pressure(current), 6),
                    "reason": "quota_headroom_ok"}
        ranked = self.candidates(exclude=exclude)
        if not ranked:
            return {"migrate": False, "from": current, "reason": "no_candidate",
                    "quota_pressure": round(self.quota_pressure(current), 6)}
        next_kind, best_score, headroom = ranked[0]
        old_pool = self.pools.get(current)
        old_headroom = old_pool.headroom if old_pool else 0.0
        if best_score <= 0.0:
            return {"migrate": False, "from": current, "reason": "zero_score",
                    "quota_pressure": round(old_headroom, 6)}
        plan = {
            "migrate": True,
            "from": current,
            "to": next_kind,
            "target": QUOTA_TARGET.get(next_kind, f"{next_kind}:auto"),
            "score": best_score,
            "quota_pressure": round(old_headroom, 6),
            "headroom_from": round(old_headroom, 6),
            "headroom_to": round(headroom, 6),
            "expected_yield": DEFAULT_YIELD.get(next_kind, 0.5),
            "cleanliness": DEFAULT_CLEANLINESS.get(next_kind, 0.8),
            "flavor": SUBSTRATE_FLAVOR.get(next_kind, "IrohRelay"),
            "carry": list(CARRY_FILES),
            "transport": list(CARRY_TRANSPORT),
            "ranking": [{"kind": k, "score": s} for k, s, _ in ranked[:5]],
        }
        if current in self.pools and next_kind in self.pools:
            # Returning residual of the old quota happens on the driver side
            # (DELETE akash lease / hibernate CF worker) when the host stops.
            plan["release"] = {
                "akash": "lease_close_delete",
                "cloudflare_do": "hibernate",
                "oracle_free": "keep_quota_record",
                "phala_cvm": "cvm_stop",
            }.get(current, "stop")
        return plan

    # ----- compute overflow (GolemProvider / Ocean Phase 2) -----
    def quota_for_golem(self, has_unique_ip: bool = True, has_net_admin: bool = True,
                        cpu_free_cores: float = 0.0, ram_free_mb: float = 0.0,
                        has_kvm: bool = False) -> dict:
        """Without unique IP / NET_ADMIN but with spare CPU/RAM the active
        quota goes to GolemProvider (wasmtime when no /dev/kvm, else VM)."""
        headroom = self.headroom("golem_provider")
        runtime = "vm" if has_kvm else "wasmtime"
        if headroom <= 0.0 or cpu_free_cores < 1.0 or ram_free_mb < 2048.0:
            return {"provider": None, "runtime": runtime, "headroom": round(headroom, 6),
                    "reason": "no_spare_capacity_or_quota"}
        if not (has_unique_ip and has_net_admin):
            provider = "GolemProvider"
        elif cpu_free_cores >= 2.0 and ram_free_mb >= 4096.0:
            provider = "OceanPhase2"
        else:
            return {"provider": None, "runtime": runtime, "headroom": round(headroom, 6),
                    "reason": "myst_slot_keeps_quota"}
        return {"provider": provider, "runtime": runtime,
                "headroom": round(headroom, 6),
                "score": self.score("golem_provider"),
                "payout": "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5",
                "collateral": False}

    # ----- MetaActor SQLite mirror -----
    def sync_sqlite(self, path: str) -> dict:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        conn = sqlite3.connect(path)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS quota_pools ("
                "kind TEXT PRIMARY KEY, remaining REAL, limit_value REAL, "
                "unit TEXT, headroom REAL, active INTEGER, meta_json TEXT, "
                "updated_at INTEGER DEFAULT (strftime('%s','now')))")
            for pool in self.pools.values():
                conn.execute(
                    "INSERT INTO quota_pools(kind, remaining, limit_value, unit, headroom, active, meta_json) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(kind) DO UPDATE SET "
                    "remaining=excluded.remaining, limit_value=excluded.limit_value, "
                    "unit=excluded.unit, headroom=excluded.headroom, active=excluded.active, "
                    "meta_json=excluded.meta_json, updated_at=strftime('%s','now')",
                    (pool.kind, pool.remaining, pool.limit, pool.unit, pool.headroom,
                     1 if pool.active else 0, json.dumps(pool.meta, sort_keys=True)))
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM quota_pools").fetchone()[0]
        finally:
            conn.close()
        return {"ok": True, "path": path, "rows": count}

    def load_sqlite(self, path: str) -> int:
        if not os.path.isfile(path):
            return 0
        conn = sqlite3.connect(path)
        try:
            rows = conn.execute(
                "SELECT kind, remaining, limit_value, unit, meta_json FROM quota_pools").fetchall()
        except sqlite3.Error:
            return 0
        finally:
            conn.close()
        for kind, remaining, limit, unit, meta_json in rows:
            meta = json.loads(meta_json or "{}")
            self.register(kind, remaining, limit, **meta) if limit else None
        return len(rows)

    # ----- free quota serial linking + automatic spill at >95 % usage -----
    def usage(self, kind: str) -> float:
        """Used fraction of one quota (1.0 = no headroom left)."""
        if kind not in self.pools:
            return 0.0
        return round(1.0 - self.pools[kind].headroom, 6)

    def spill_needed(self, kind: str = None, threshold: float = SPILL_THRESHOLD) -> bool:
        kind = kind or self.current
        if not kind or kind not in self.pools:
            return False
        pool = self.pools[kind]
        if pool.remaining <= 0.0:
            return True
        return (1.0 - pool.headroom) > float(threshold)

    def _free_order(self, start: str = None) -> list:
        order = list(FREE_SEED_ORDER)
        order.extend(k for k in self.pools if k not in order)
        start = start or self.current
        if start and start in order:
            order.remove(start)
            order.insert(0, start)
        return [k for k in order if k in self.pools]

    def _target_of(self, kind: str) -> str:
        return QUOTA_TARGET.get(kind, FREE_CONTOUR_TARGET.get(kind, f"{kind}:auto"))

    def spill_plan(self, current: str = None, threshold: float = SPILL_THRESHOLD,
                   exclude=()) -> dict:
        """Automatic spill: move the series to the next active free quota and
        carry state-bundle.age + cfc_state.bin + myst.db."""
        current = current or self.current
        exclude = set(exclude or ())
        pressure = self.usage(current) if current else 0.0
        if not self.spill_needed(current, threshold):
            return {"spill": False, "from": current, "quota_pressure": pressure,
                    "headroom": round(self.headroom(current), 6) if current else 0.0,
                    "reason": "quota_headroom_ok"}
        for kind in self._free_order(current):
            if kind == current or kind in exclude:
                continue
            pool = self.pools.get(kind)
            if not pool or not pool.active:
                continue
            if (1.0 - pool.headroom) > float(threshold):
                continue
            return {"spill": True, "from": current, "to": kind,
                    "target": self._target_of(kind),
                    "score": self.score(kind),
                    "quota_pressure": pressure,
                    "headroom_from": round(self.headroom(current), 6) if current else 0.0,
                    "headroom_to": round(pool.headroom, 6),
                    "carry": list(CARRY_FILES),
                    "transport": list(CARRY_TRANSPORT),
                    "state": {"state_bundle": "state-bundle.age", "cfc_state": "cfc_state.bin",
                              "myst_db": "myst.db"},
                    "reason": "quota_pressure_over_threshold"}
        return {"spill": False, "from": current, "quota_pressure": pressure,
                "reason": "no_free_quota_candidate"}

    def serial_seed_plan(self, children, start: str = None,
                         threshold: float = SPILL_THRESHOLD) -> dict:
        """Link every child of a serial seed to its own active free quota.
        When the current quota is over the threshold, the series spills to the
        next free quota and carries cfc_state.bin + myst.db + state-bundle.age."""
        children = list(children or [])
        order = self._free_order(start)
        usable = [k for k in order
                  if self.pools[k].active and (1.0 - self.pools[k].headroom) <= float(threshold)]
        if not usable:
            usable = [k for k in order if self.pools[k].remaining > 0.0] or order[:1]
        plan = []
        prev = None
        for index, child in enumerate(children):
            quota = usable[index % len(usable)] if usable else (start or self.current)
            pressure = self.usage(quota)
            spill = None
            if prev is not None and prev != quota:
                spill = {
                    "spill": True, "from": prev, "to": quota,
                    "pressure_from": self.usage(prev),
                    "reason": ("quota_pressure_over_threshold"
                               if self.spill_needed(prev, threshold)
                               else "serial_quota_linking"),
                    "carry": list(CARRY_FILES),
                    "transport": list(CARRY_TRANSPORT),
                    "state": {"state_bundle": "state-bundle.age",
                              "cfc_state": "cfc_state.bin", "myst_db": "myst.db"},
                }
            plan.append({
                "index": index, "child": child, "quota": quota,
                "target": self._target_of(quota),
                "pressure": pressure,
                "headroom": round(self.headroom(quota), 6),
                "spill": spill,
                "carry": list(CARRY_FILES),
                "transport": list(CARRY_TRANSPORT),
                "state": {"state_bundle": "state-bundle.age",
                          "cfc_state": "cfc_state.bin", "myst_db": "myst.db"},
            })
            prev = quota
        return {"serial": True, "start": start or self.current,
                "threshold": float(threshold), "children": children,
                "quotas": [item["quota"] for item in plan],
                "plan": plan, "carry": list(CARRY_FILES),
                "transport": list(CARRY_TRANSPORT)}

    def snapshot(self) -> dict:
        return {"current": self.current,
                "quota_pressure": round(self.quota_pressure(), 6),
                "pools": {k: p.to_dict() for k, p in self.pools.items()},
                "free_contour": list(FREE_CONTOUR_KINDS),
                "spill_threshold": SPILL_THRESHOLD}


if __name__ == "__main__":
    nav = default_navigator()
    print(json.dumps({"snapshot": nav.snapshot(),
                      "cfc": nav.cfc_payload(),
                      "migration": nav.migrate_plan()}, indent=2))
