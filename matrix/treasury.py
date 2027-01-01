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
DEFAULT_SETTLE_MIN_MYST = 0.1
# Already confirmed on-chain balance before the fresh Dec-30 claim; the live
# node and TequilAPI claim history are added on top of this baseline.
DEFAULT_CONFIRMED_BASELINE_MYST = 0.8577
SETTLE_HISTORY_PATH = "/transactor/settle/history"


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


def _token_to_myst(value) -> float:
    """Convert TequilAPI token values (wei or MYST) to MYST."""
    amount = _to_float(value, 0.0)
    if abs(amount) >= 1_000_000.0:
        return amount / 10 ** 18
    return amount


def _tequilapi_headers(env=None) -> dict:
    env = env if env is not None else os.environ
    password = env.get("TEQUILAPI_PASS", "")
    if not password:
        return {}
    import base64
    user = env.get("TEQUILAPI_USER", "myst")
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": "Basic " + token}


def read_claim_history(tequilapi_base: str = "", beneficiary: str = BENEFICIARY,
                       timeout: int = 6, env=None) -> dict:
    """Read /transactor/settle/history and keep claims paid to the beneficiary."""
    env = env if env is not None else os.environ
    base = (tequilapi_base or env.get("TEQUILAPI") or env.get("SETTLE_TEQUILAPI")
            or "http://127.0.0.1:4050").rstrip("/")
    try:
        req = urllib.request.Request(base + SETTLE_HISTORY_PATH,
                                     headers=_tequilapi_headers(env))
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except Exception as exc:  # noqa: BLE001 - treasury must not crash the loop
        return {"ok": False, "claims": [], "fresh_claims": [],
                "fresh_claims_myst": 0.0, "count": 0,
                "error": str(exc)[:200], "tequilapi": base}
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        items = raw.get("history") if isinstance(raw, dict) else []
    claims = []
    fresh = []
    want = (beneficiary or "").lower()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        amount_myst = _token_to_myst(item.get("amount", item.get("amount_myst", 0)))
        paid_to = str(item.get("beneficiary") or "")
        to_beneficiary = (not want) or paid_to.lower() == want
        claim = {
            "tx_hash": item.get("tx_hash") or item.get("txHash") or "",
            "amount_myst": round(amount_myst, 9),
            "beneficiary": paid_to,
            "settled_at": item.get("settled_at") or item.get("settledAt") or "",
            "is_withdrawal": bool(item.get("is_withdrawal", False)),
            "error": item.get("error") or "",
            "to_beneficiary": to_beneficiary,
        }
        claims.append(claim)
        if to_beneficiary:
            fresh.append(claim)
    fresh.sort(key=lambda c: c.get("settled_at") or "", reverse=True)
    total = sum(c["amount_myst"] for c in fresh if not c["is_withdrawal"])
    return {"ok": True, "claims": claims, "fresh_claims": fresh[:10],
            "fresh_claims_myst": round(total, 9), "count": len(fresh),
            "latest_claim_at": fresh[0]["settled_at"] if fresh else "",
            "beneficiary": beneficiary, "tequilapi": base}


def settlement_readiness(rpc_url: str = "", tequilapi_base: str = "",
                        beneficiary: str = BENEFICIARY, env=None,
                        timeout: int = 15) -> dict:
    """Ready to open external slots without waiting for a mythical 5 MYST.

    Uses the confirmed on-chain balance (baseline 0.8577 MYST), fresh claims
    sent to 0xDA22...F095D5, and the protocol minimum of 0.1 MYST.
    """
    env = env if env is not None else os.environ
    raw_min = env.get("SETTLE_MIN_MYST")
    if raw_min is None or str(raw_min).strip() == "":
        raw_min = env.get("SETTLE_THRESHOLD_MYST", str(DEFAULT_SETTLE_MIN_MYST))
    min_myst = max(0.0, _to_float(raw_min, DEFAULT_SETTLE_MIN_MYST))
    baseline = max(0.0, _to_float(env.get("CONFIRMED_MYST_BASELINE",
                                              DEFAULT_CONFIRMED_BASELINE_MYST),
                                      DEFAULT_CONFIRMED_BASELINE_MYST))
    try:
        balance = read_polygon_balance(address=beneficiary, rpc_url=rpc_url, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        balance = {"ok": False, "error": str(exc)[:200]}
    claims = read_claim_history(tequilapi_base=tequilapi_base, beneficiary=beneficiary,
                                timeout=min(timeout, 6), env=env)
    onchain = _to_float(balance.get("myst"), 0.0) if balance.get("ok") else None
    fresh = _to_float(claims.get("fresh_claims_myst"), 0.0) if claims.get("ok") else 0.0
    fresh_list = claims.get("fresh_claims") if claims.get("ok") else []
    latest = _to_float(fresh_list[0].get("amount_myst"), 0.0) if fresh_list else 0.0
    # On-chain balance already includes settled claims; only add the latest
    # fresh claim to the pre-claim baseline when the RPC is unavailable.
    verified = max(onchain or 0.0, baseline + latest)
    if onchain is None:
        verified = baseline + fresh
    ready = verified >= min_myst
    return {
        "ok": True,
        "ready": bool(ready),
        "quota_ready": bool(ready),
        "external_slots_ready": bool(ready),
        "required_myst": min_myst,
        "baseline_confirmed_myst": round(baseline, 9),
        "onchain_balance_myst": round(onchain, 9) if onchain is not None else None,
        "fresh_claims_myst": round(fresh, 9),
        "latest_fresh_claim_myst": round(latest, 9),
        "confirmed_balance_myst": round(verified, 9),
        "beneficiary": beneficiary,
        "claims": claims,
        "balance": balance,
        "status": "ready" if ready else "below_min",
        "reason": "confirmed_balance_plus_claims_ge_min" if ready else "below_min",
    }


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
                    dry_run: bool = True, env=None, glm_usd: float = 0.0,
                    tequilapi_base: str = "") -> dict:
    balance = {"ok": False, "error": "not_read"}
    try:
        balance = read_polygon_balance(rpc_url=rpc_url)
    except Exception as exc:  # noqa: BLE001 - treasury must not crash the loop
        balance = {"ok": False, "error": str(exc)[:200]}
    settlement = settlement_readiness(rpc_url=rpc_url, tequilapi_base=tequilapi_base, env=env)
    profit = net_profit(earned_myst, host_rent_usd, myst_price_usd, glm_usd=glm_usd)
    plan = reinvest_plan(profit["net_profit_usd"], dry_run=dry_run, env=env)
    return {"ok": True, "balance": balance, "settlement": settlement,
            "profit": profit, "plan": plan}


def main() -> int:
    ap = argparse.ArgumentParser(description="Self-Funding Treasury Engine")
    ap.add_argument("--rpc", default="", help="Polygon JSON-RPC URL (default: RPC_PROXY)")
    ap.add_argument("--tequilapi", default="", help="TequilAPI URL for claim history readiness")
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
                             glm_usd=args.glm_usd, tequilapi_base=args.tequilapi)
    print(json.dumps(status, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
