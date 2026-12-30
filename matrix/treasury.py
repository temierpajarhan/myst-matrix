#!/usr/bin/env python3
"""Self-Funding Treasury Engine.

Reads the real MYST balance of the payout wallet on Polygon through the local
`rpc-proxy` (or any JSON-RPC URL), computes the net profit of a slot and plans
a guarded reinvestment into new DePIN slots.  Reinvestment is a dry run unless
`--execute` is given, and is always capped by `MAX_REINVEST_PCT`.
"""
import argparse
import json
import os
import urllib.request

BENEFICIARY = "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"
MYST_TOKEN_POLYGON = os.environ.get("MYST_TOKEN_POLYGON",
                                   "0x1379E8886A944d2D9d440b3d88DF536Aea08d9F3")
BALANCE_OF_SELECTOR = "0x70a08231"
DEFAULT_MAX_REINVEST_PCT = 50.0
FREE_SLOT_COST_USD = 0.0


def _to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _rpc_url(rpc_url: str = "") -> str:
    return (rpc_url or os.environ.get("POLYGON_RPC_URL")
            or os.environ.get("RPC_PROXY")
            or "https://polygon-bor-rpc.publicnode.com").strip()


def read_polygon_balance(address: str = BENEFICIARY, rpc_url: str = "",
                         token: str = "", timeout: int = 15) -> dict:
    """eth_call balanceOf(address) on Polygon -> MYST balance (18 decimals)."""
    rpc_url = _rpc_url(rpc_url)
    token = (token or MYST_TOKEN_POLYGON).lower()
    padded = address.lower().replace("0x", "").rjust(64, "0")
    body = {
        "jsonrpc": "2.0", "id": 1, "method": "eth_call",
        "params": [{"to": token,
                    "data": BALANCE_OF_SELECTOR + padded}, "latest"],
    }
    req = urllib.request.Request(
        rpc_url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    if "error" in raw:
        raise RuntimeError(f"polygon rpc error: {raw['error']}")
    result = str(raw.get("result") or "0x0")
    wei = int(result, 16)
    return {"ok": True, "address": address, "rpc": rpc_url,
            "token": token, "raw": wei, "myst": wei / 10 ** 18}


def net_profit(earned_myst_usd: float, host_rent_usd: float = 0.0,
               myst_price_usd: float = None, glm_usd: float = 0.0) -> dict:
    """net_profit = earned_myst_usd + glm_usd - host_rent_usd."""
    if myst_price_usd is not None:
        earned_myst_usd = _to_float(earned_myst_usd) * _to_float(myst_price_usd)
    earned = _to_float(earned_myst_usd)
    glm = max(0.0, _to_float(glm_usd))
    rent = _to_float(host_rent_usd)
    profit = earned + glm - rent
    return {"earned_myst_usd": round(earned, 6),
            "golem_glm_usd": round(glm, 6),
            "host_rent_usd": round(rent, 6),
            "net_profit_usd": round(profit, 6),
            "profitable": profit > 0.0}


def max_reinvest_pct(env=None) -> float:
    env = env if env is not None else os.environ
    pct = _to_float(env.get("MAX_REINVEST_PCT", DEFAULT_MAX_REINVEST_PCT),
                    DEFAULT_MAX_REINVEST_PCT)
    return max(0.0, min(100.0, pct))


def reinvest_plan(profit_usd: float, max_reinvest_pct_value: float = None,
                  slot_cost_usd: float = FREE_SLOT_COST_USD,
                  dry_run: bool = True, env=None) -> dict:
    """Auto-distribute profit into new DePIN slots, guarded and dry-run."""
    cap_pct = (max_reinvest_pct(env) if max_reinvest_pct_value is None
               else max(0.0, min(100.0, _to_float(max_reinvest_pct_value))))
    profit = _to_float(profit_usd)
    budget = max(0.0, profit) * cap_pct / 100.0
    slots = 0 if slot_cost_usd <= 0 else int(budget // slot_cost_usd)
    plan = {
        "dry_run": bool(dry_run),
        "max_reinvest_pct": cap_pct,
        "profit_usd": round(profit, 6),
        "reinvest_budget_usd": round(budget, 6),
        "remaining_usd": round(profit - budget, 6) if profit > 0 else round(profit, 6),
        "new_slots": slots,
        "actions": [],
    }
    if profit <= 0:
        plan["reason"] = "no_profit"
        return plan
    if budget <= 0:
        plan["reason"] = "guard_zero"
        return plan
    plan["reason"] = "ok"
    plan["actions"].append({"action": "fund_new_depin_slots" if slots else "reserve_profit",
                            "amount_usd": round(budget, 6), "dry_run": bool(dry_run)})
    return plan


def treasury_status(rpc_url: str = "", earned_myst: float = 0.0,
                    host_rent_usd: float = 0.0, myst_price_usd: float = None,
                    dry_run: bool = True, env=None, glm_usd: float = 0.0) -> dict:
    balance = {"ok": False, "error": "not_read"}
    try:
        balance = read_polygon_balance(rpc_url=rpc_url)
    except Exception as exc:  # noqa: BLE001 - treasury must not crash the loop
        balance = {"ok": False, "error": str(exc)[:200]}
    profit = net_profit(earned_myst, host_rent_usd, myst_price_usd, glm_usd=glm_usd)
    plan = reinvest_plan(profit["net_profit_usd"], dry_run=dry_run, env=env)
    return {"ok": True, "balance": balance, "profit": profit, "plan": plan}


def main() -> int:
    ap = argparse.ArgumentParser(description="Self-Funding Treasury Engine")
    ap.add_argument("--rpc", default="", help="Polygon JSON-RPC URL (default: RPC_PROXY)")
    ap.add_argument("--address", default=os.environ.get("BENEFICIARY", BENEFICIARY))
    ap.add_argument("--earned-myst", type=float, default=_to_float(os.environ.get("EARNED_MYST_USD", 0)))
    ap.add_argument("--myst-price", type=float, default=None)
    ap.add_argument("--host-rent-usd", type=float, default=_to_float(os.environ.get("HOST_RENT_USD", 0)))
    ap.add_argument("--glm-usd", type=float, default=_to_float(os.environ.get("GOLEM_GLM_USD", 0)),
                    help="GolemProvider GLM income in USD")
    ap.add_argument("--execute", action="store_true", help="disable dry-run (still needs MAX_REINVEST_PCT)")
    args = ap.parse_args()
    status = treasury_status(args.rpc, args.earned_myst, args.host_rent_usd,
                             args.myst_price, dry_run=not args.execute,
                             glm_usd=args.glm_usd)
    print(json.dumps(status, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
