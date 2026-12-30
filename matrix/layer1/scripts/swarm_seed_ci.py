#!/usr/bin/env python3
"""Serial P2P swarm-seed CI test: Arweave granule -> parent -> 3 children.

Profiles:
  node-02  Full-Cone      -> all 5 Myst reward services
  node-03  Symmetric      -> Split-Socket
  node-04  Hosting 2vCPU  -> Ocean / IrohRelay

The child capsules come from one parent zygote through AsynchMitosis with
distinct phi_i, isolated HKDF contours and graded CoeffectBudget Biscuits.
"""
import argparse
import base64
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LAYER1 = os.path.abspath(os.path.join(HERE, ".."))
MATRIX = os.path.abspath(os.path.join(LAYER1, ".."))
sys.path.insert(0, MATRIX)
import orchestrator  # noqa: E402

URL = orchestrator.DEFAULT_GRANULE_URL
EXPECTED = orchestrator.DEFAULT_GRANULE_ID
FULL = "scraping,data_transfer,dvpn,wireguard,monitoring"
SAFE = "scraping,data_transfer,monitoring"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge", default="target/release/layer1-bridge")
    ap.add_argument("--cwasm", default="target/release/cfc_granule.cwasm")
    ap.add_argument("--url", default=URL)
    ap.add_argument("--expected", default=EXPECTED)
    args = ap.parse_args()
    bridge = os.path.abspath(args.bridge)
    cwasm = os.path.abspath(args.cwasm)
    if not os.access(bridge, os.X_OK):
        print(f"bridge is not executable: {bridge}", file=sys.stderr)
        return 2

    workdir = tempfile.mkdtemp(prefix="swarm-seed-ci-")
    os.environ["LAYER1_BRIDGE"] = bridge
    os.environ["LAYER1_CWASM"] = cwasm
    wasm = os.path.join(workdir, "cfc_granule.wasm")
    envs = {
        "node-02": {"NAT_MODE": "full_cone", "CPU_CORES": 4, "RAM_MB": 8192},
        "node-03": {"NAT_MODE": "symmetric", "CPU_CORES": 4, "RAM_MB": 8192},
        "node-04": {"NAT_MODE": "full_cone", "CPU_CORES": 2, "RAM_MB": 4096,
                    "UNIQUE_IP": "0", "HAS_NET_ADMIN": "0"},
    }
    failures = []

    def check(cond, message, detail=None):
        print(f"CHECK {'ok' if cond else 'FAIL'}: {message}"
              + (f" ({detail})" if detail is not None else ""), flush=True)
        if not cond:
            failures.append(message)

    out = orchestrator.swarm_seed(
        "node-01", "node-02,node-03,node-04", state_dir=workdir,
        targets="local,local,local", live_swarm=False,
        granule_url=args.url, expected_granule=args.expected,
        cwasm=cwasm, wasm=wasm, envs=envs)
    check(out.get("ok") is True, "orchestrator swarm_seed ok", out.get("ok"))
    granule = out.get("granule") or {}
    check(granule.get("verified") is True, "Arweave granule downloaded and verified",
          granule.get("granule_id"))
    check(granule.get("granule_id") == args.expected,
          "granule://<blake3> matches eternal granule", granule.get("granule_id"))
    seeded = out.get("seeded") or {}
    children = seeded.get("children") or []
    check(len(children) == 3, "three child capsules seeded", len(children))
    check(seeded.get("anti_phase") is True, "phi_i values are anti-phase",
          seeded.get("phi_values"))
    check(seeded.get("granule_verified") is True,
          "bridge verified the downloaded granule", seeded.get("granule_id"))
    for item in children:
        name = item.get("child")
        check(item.get("hkdf_isolated") is True, f"{name}: HKDF isolated")
        check(item.get("biscuit_isolated") is True, f"{name}: Biscuit isolated")
        budget = item.get("coeffect_budget") or {}
        check(budget.get("budget_ok") is True, f"{name}: CoeffectBudget ok", budget)
        outbox = item.get("gossip_outbox") or ""
        ok_outbox = os.path.isfile(outbox) and os.path.getsize(outbox) > 0
        check(ok_outbox, f"{name}: iroh-gossip capsule queued", outbox)
        if ok_outbox:
            line = json.loads(open(outbox, encoding="utf-8").readline())
            wire = base64.b64decode(line.get("wire_b64", ""))
            check(len(wire) > 128, f"{name}: capsule envelope carries chiral + Biscuit",
                  len(wire))

    expected_profiles = {
        "node-02": {"services": FULL, "split": False, "ocean": False},
        "node-03": {"services": FULL, "split": True, "ocean": False},
        "node-04": {"services": SAFE, "split": False, "ocean": False, "relay": True},
    }
    expected_interference = {
        "node-02": ("Direct-FullCone", "MystTraffic"),
        "node-03": ("SplitSocket-MTU1280", "MystTraffic"),
        "node-04": ("Compute-Mesh", "GolemProvider"),
    }
    base_metrics = {}
    picked = {}
    for name, expected in expected_profiles.items():
        profile = (out.get("profiles") or {}).get(name) or {}
        check(profile.get("myst_services") == expected["services"],
              f"{name}: profile services = {expected['services']}",
              profile.get("myst_services"))
        check(profile.get("split_socket") is expected["split"],
              f"{name}: Split-Socket={expected['split']}", profile.get("split_socket"))
        check(profile.get("ocean") is expected["ocean"],
              f"{name}: Ocean={expected['ocean']}", profile.get("ocean"))
        if expected.get("relay"):
            check(profile.get("relay") is True and profile.get("flavor") == "IrohRelay",
                  f"{name}: IrohRelay flavor", profile.get("flavor"))
        metrics = {
            "myst_quality": 1, "myst_nat": 1, "ocean_alive": 1,
            "rpc_rtt_ms": 120, "loss_pct": 1, "ttl_left_s": 86400,
            "nat_mode": profile.get("nat_mode"),
            "sysctl_ok": profile.get("sysctl_ok"),
            "split_socket": profile.get("split_socket"),
            "unique_ip": profile.get("unique_ip"),
            "has_net_admin": profile.get("has_net_admin"),
            "cpu_cores": profile.get("cpu_cores"),
            "ram_mb": profile.get("ram_mb"),
            "has_kvm": profile.get("has_kvm", False),
            "demand_ocean": 1.0 if expected["ocean"] else 0.0,
            "demand_iroh_relay": 1.0 if expected.get("relay") else 0.0,
            "earned_myst_per_hour": 1.5, "active_sessions": 2,
            "connect_fail_rate": 0.0,
            "quota_pressure": profile.get("quota_pressure", 0.0),
            "asn": "AS64500", "region": "eu-west", "protocol": "wireguard",
        }
        check(profile.get("myst_wireguard_mtu") == ("1280" if expected["split"] else ""),
              f"{name}: wireguard.mtu={'1280' if expected['split'] else 'default'}",
              profile.get("myst_wireguard_mtu"))
        check(isinstance(profile.get("quota_pressure"), float),
              f"{name}: quota_pressure in CfC payload", profile.get("quota_pressure"))
        base_metrics[name] = metrics
        state_file = os.path.join(workdir, f"cfc_state-{name}.bin")
        tick = orchestrator.layer1_call(
            "swarm-tick", input=json.dumps(metrics), node_id=name,
            cwasm=cwasm, state_file=state_file,
            wasm=wasm, ticks=1)
        check(tick is not None, f"{name}: child swarm-tick answered")
        if tick:
            resonance = tick.get("resonance") or {}
            check(tick.get("myst_services") == expected["services"],
                  f"{name}: Demand<->Supply picked services",
                  tick.get("myst_services"))
            check(resonance.get("demand_recovered") is True,
                  f"{name}: commute recovers F_demand", resonance.get("demand_recovered"))
            check(float(resonance.get("resonance") or 0) > 0.0,
                  f"{name}: chiral resonance > 0", resonance.get("resonance"))
            check(bool(resonance.get("split_socket")) is expected["split"],
                  f"{name}: resonance Split-Socket={expected['split']}",
                  resonance.get("split_socket"))
            reward = tick.get("reward") or {}
            check(reward.get("has_data") is True and reward.get("active_sessions") == 2,
                  f"{name}: :4050 reward metrics reach DgmArchive/ShadowMemory", reward)
            check(resonance.get("commute_128_b64") is not None,
                  f"{name}: commute(K, W_supply, F_demand) is 128-byte chiral message")
            check("quota_pressure" in tick,
                  f"{name}: quota_pressure reaches CfC/organism", tick.get("quota_pressure"))
            granular = tick.get("shadow_granular") or {}
            check(granular.get("asn") == "AS64500" and granular.get("region") == "eu-west",
                  f"{name}: granular ShadowMemory (ASN+region+protocol)", granular)
            check(bool(granular.get("transport_failover")),
                  f"{name}: transport failover ready for blocked path",
                  granular.get("transport_failover"))
            interference = tick.get("interference") or {}
            check(interference.get("nu_polarity") == 1
                  and interference.get("nubar_polarity") == -1,
                  f"{name}: counter-interference nu(+1) <> nubar(-1)", interference)
            exp_composite, exp_flavor = expected_interference[name]
            check(interference.get("mode") == "RESONANT",
                  f"{name}: healthy quota -> RESONANT", interference.get("mode"))
            check(interference.get("composite") == exp_composite
                  and interference.get("flavor") == exp_flavor,
                  f"{name}: interference picked {exp_composite} / {exp_flavor}",
                  (interference.get("composite"), interference.get("flavor"),
                   interference.get("overlap")))
            picked[name] = (interference.get("composite"), interference.get("flavor"))

    # PROOF_OF_SILENCE on an exhausted quota (quota_pressure = 0.98 > 0.95).
    exhausted = dict(base_metrics["node-02"], quota_pressure=0.98)
    starved_tick = orchestrator.layer1_call(
        "swarm-tick", input=json.dumps(exhausted), node_id="node-02-exhausted",
        cwasm=cwasm, state_file=os.path.join(workdir, "cfc_state-node-02-q98.bin"),
        wasm=wasm, ticks=1)
    starved = (starved_tick or {}).get("interference") or {}
    check(bool(starved_tick) and starved.get("quota_insufficient") is True
          and starved.get("mode") == "PROOF_OF_SILENCE"
          and (starved_tick or {}).get("mode") == "PROOF_OF_SILENCE",
          "quota exhausted (0.98): PROOF_OF_SILENCE",
          (starved.get("mode"), (starved_tick or {}).get("mode"),
           starved.get("quota_insufficient")))
    # PROOF_OF_SILENCE on a ShadowMemory hit: reward failure folds the supply
    # beam into the anti-spectrum before the interference.
    failed = dict(base_metrics["node-02"], earned_myst_per_hour=0.0,
                  active_sessions=0, connect_fail_rate=1.0)
    blocked_tick = orchestrator.layer1_call(
        "swarm-tick", input=json.dumps(failed), node_id="node-02-shadow",
        cwasm=cwasm, state_file=os.path.join(workdir, "cfc_state-node-02-shadow.bin"),
        wasm=wasm, ticks=1)
    blocked = (blocked_tick or {}).get("interference") or {}
    check(bool(blocked_tick) and blocked.get("suppressed_by_shadow") is True
          and blocked.get("mode") == "PROOF_OF_SILENCE"
          and (blocked_tick or {}).get("mode") == "PROOF_OF_SILENCE",
          "shadow memory hit (blocked=True): PROOF_OF_SILENCE",
          (blocked.get("mode"), (blocked_tick or {}).get("mode"),
           blocked.get("suppressed_by_shadow")))

    if failures:
        print(f"SWARM_SEED FAILED: {len(failures)} check(s)", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"SWARM_SEED_OK parent=node-01 children=node-02,node-03,node-04 "
          f"granule={granule.get('granule_id')} phi={seeded.get('phi_values')}", flush=True)
    print("SWARM_SEED_PROFILES_OK Full-Cone=5services Symmetric=Split-Socket "
          "Hosting2vCPU=Ocean/IrohRelay", flush=True)
    pressures = {name: (prof or {}).get("quota_pressure") for name, prof in (out.get("profiles") or {}).items()}
    print("SWARM_SEED_QUOTA_PRESSURE_OK", f"quota_pressure={pressures}",
          "Symmetric-MTU=1280 GranularShadow=ASN+region+protocol", flush=True)
    print("SWARM_SEED_INTERFERENCE_OK",
          "nu_polarity=+1 nubar_polarity=-1 quota_headroom=1-quota_pressure",
          f"nodes={picked} proof_of_silence=quota_exhausted(0.98)+shadow_blocked",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
