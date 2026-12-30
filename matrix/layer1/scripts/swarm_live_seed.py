#!/usr/bin/env python3
"""seed-pole driver of swarm-live-flight.

Downloads the eternal Arweave granule, verifies granule://<blake3>, runs
`--op swarm-seed` for node-02, node-03 (serial P2P seeding of two children)
and writes the task document that is published to live nostr:// (kind:30078).
"""
import argparse
import json
import os
import socket
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MATRIX = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, MATRIX)
import orchestrator  # noqa: E402


def public_ip() -> str:
    try:
        with urllib.request.urlopen("https://ifconfig.me/ip", timeout=8) as resp:
            return resp.read().decode().strip()
    except Exception:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge", required=True)
    ap.add_argument("--cwasm", required=True)
    ap.add_argument("--wasm", required=True)
    ap.add_argument("--url", default=orchestrator.DEFAULT_GRANULE_URL)
    ap.add_argument("--expected", default=orchestrator.DEFAULT_GRANULE_ID)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--parent", default="node-01")
    ap.add_argument("--children", default="node-02,node-03")
    args = ap.parse_args()
    os.makedirs(args.state_dir, exist_ok=True)
    os.environ["LAYER1_BRIDGE"] = os.path.abspath(args.bridge)
    os.environ["LAYER1_CWASM"] = os.path.abspath(args.cwasm)
    os.environ["LAYER1_WASM"] = os.path.abspath(args.wasm)
    os.environ["LAYER1_STATE_DIR"] = os.path.abspath(args.state_dir)
    children = [c.strip() for c in args.children.split(",") if c.strip()]
    envs = {
        "node-02": {"NAT_MODE": "full_cone", "CPU_CORES": "4", "RAM_MB": "8192"},
        "node-03": {"NAT_MODE": "symmetric", "CPU_CORES": "4", "RAM_MB": "8192"},
    }
    out = orchestrator.swarm_seed(
        args.parent, children, state_dir=args.state_dir,
        targets=",".join(["local"] * len(children)), live_swarm=False,
        granule_url=args.url, expected_granule=args.expected,
        cwasm=args.cwasm, wasm=args.wasm, envs=envs)
    granule = out.get("granule") or {}
    seeded = out.get("seeded") or {}
    by_child = {c.get("child"): c for c in (seeded.get("children") or []) if isinstance(c, dict)}
    failures = []
    if not out.get("ok"):
        failures.append("swarm_seed not ok")
    if granule.get("granule_id") != args.expected or not granule.get("verified"):
        failures.append(f"granule verify failed: {granule.get('granule_id')}")
    if len(by_child) != len(children):
        failures.append(f"seeded children mismatch: {sorted(by_child)}")
    if not seeded.get("granule_verified"):
        failures.append("bridge did not verify the granule")
    roles = {"node-02": "worker-pole-a", "node-03": "worker-pole-b"}
    tasks = []
    for name in children:
        prof = (out.get("profiles") or {}).get(name) or {}
        capsule = by_child.get(name) or {}
        tasks.append({
            "node": name,
            "role": roles.get(name, "worker-pole"),
            "qpu": "relay",
            "parent": args.parent,
            "granule_id": granule.get("granule_id"),
            "granule_url": args.url,
            "child_pcd_digest": capsule.get("child_pcd_digest"),
            "chiral_b64": capsule.get("chiral_b64"),
            "chiral_bytes": 128,
            "hkdf_isolated": capsule.get("hkdf_isolated"),
            "biscuit_isolated": capsule.get("biscuit_isolated"),
            "myst_services": prof.get("myst_services"),
            "split_socket": prof.get("split_socket"),
            "myst_wireguard_mtu": prof.get("myst_wireguard_mtu"),
            "nat_mode": prof.get("nat_mode"),
            "quota_pressure": prof.get("quota_pressure"),
            "handshake": {"text": "swarm-live-flight-gen1", "gen": 1, "next_gen": 2},
        })
    quota_plan = out.get("quota_plan") or {}
    for task in tasks:
        for item in quota_plan.get("plan") or []:
            if item.get("child") == task["node"]:
                task["quota"] = item.get("quota")
                task["quota_target"] = item.get("target")
                task["carry"] = item.get("carry")
    doc = {
        "schema": "swarm-live-seed/v1",
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "seed_host": socket.gethostname(),
        "seed_public_ip": public_ip(),
        "granule_id": granule.get("granule_id"),
        "granule_url": args.url,
        "parent": args.parent,
        "phi_values": seeded.get("phi_values"),
        "anti_phase": seeded.get("anti_phase"),
        "quota_plan": quota_plan,
        "tasks": tasks,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    print("SEED_TASKS " + json.dumps({
        "ok": not failures, "children": [t["node"] for t in tasks],
        "granule_id": granule.get("granule_id"), "verified": granule.get("verified"),
        "phi_values": seeded.get("phi_values"), "anti_phase": seeded.get("anti_phase"),
        "services": {t["node"]: t["myst_services"] for t in tasks},
        "quotas": {t["node"]: t.get("quota") for t in tasks},
    }, separators=(",", ":")))
    if failures:
        print("SEED FAILED: " + "; ".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
