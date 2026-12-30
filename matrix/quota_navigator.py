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
}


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

    def snapshot(self) -> dict:
        return {"current": self.current,
                "quota_pressure": round(self.quota_pressure(), 6),
                "pools": {k: p.to_dict() for k, p in self.pools.items()}}


if __name__ == "__main__":
    nav = default_navigator()
    print(json.dumps({"snapshot": nav.snapshot(),
                      "cfc": nav.cfc_payload(),
                      "migration": nav.migrate_plan()}, indent=2))
