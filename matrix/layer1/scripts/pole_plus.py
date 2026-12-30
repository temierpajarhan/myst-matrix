#!/usr/bin/env python3
"""worker-pole-b driver: Pole + of the live dialectica-node over iroh 1.7.

Reads the Pole - endpoint from live nostr:// (kind:30078, d=<endpoint_d>),
connects over the public internet with `--op dialectica-node --role plus`,
sends the rlnc-distilled payload, receives bwd_feedback, moves gen 1 -> 2,
checks the granule content address and publishes the result back to nostr://.

Pole - restarts every ~30 s and republishes a fresh endpoint, so Pole +
retries with the newest endpoint from nostr:// (`--attempts`).
"""
import argparse
import json
import os
import subprocess
import sys
import threading


def run_bridge(cmd, timeout):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, bufsize=1)
    events = []
    raw = []
    def out():
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            raw.append(line)
            print("[plus] " + line, flush=True)
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    def err():
        for line in proc.stderr:
            print("[plus!] " + line.rstrip(), flush=True)
    t1 = threading.Thread(target=out, daemon=True)
    t2 = threading.Thread(target=err, daemon=True)
    t1.start(); t2.start()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
    t1.join(timeout=3); t2.join(timeout=3)
    return proc.returncode, events, raw


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge", required=True)
    ap.add_argument("--wasm", required=True)
    ap.add_argument("--gen", type=int, default=1)
    ap.add_argument("--text", default="swarm-live-flight-gen1")
    ap.add_argument("--endpoint-d", required=True)
    ap.add_argument("--endpoint-file", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--plus-result-d", default="")
    ap.add_argument("--nostr-bus", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "nostr_bus.mjs"))
    ap.add_argument("--wait-timeout", type=int, default=90)
    ap.add_argument("--run-timeout", type=int, default=120)
    ap.add_argument("--attempts", type=int, default=6)
    args = ap.parse_args()
    expected_granule = os.environ.get("EXPECTED_GRANULE", "granule://851812086d292c34a37b0b410fba27062e5e0a40cce5cecd47caa8e668850b81")

    peer = ""
    endpoint_doc = {}
    result = None
    failures = []
    raw_tail = []
    for attempt in range(1, args.attempts + 1):
        print("PLUS_ATTEMPT=%d" % attempt, flush=True)
        code, text = nostr_wait(args)
        if code != 0:
            failures = ["endpoint not found on nostr://"]
            print("PLUS_RETRY attempt=%d endpoint not found" % attempt, flush=True)
            continue
        try:
            with open(args.endpoint_file, encoding="utf-8") as fh:
                endpoint_doc = json.loads(fh.read())
        except Exception as exc:
            failures = ["bad endpoint file: %s" % exc]
            continue
        peer = endpoint_doc.get("endpoint_id") or ""
        if not peer:
            failures = ["no endpoint_id in nostr event"]
            continue
        print("PLUS_PEER=" + peer + " from=" + str(endpoint_doc.get("host")), flush=True)
        code, events, raw = run_bridge(
            [os.path.abspath(args.bridge), "--op", "dialectica-node", "--role", "plus",
             "--text", args.text, "--gen", str(args.gen), "--peer", peer,
             "--wasm", os.path.abspath(args.wasm)], args.run_timeout)
        raw_tail = raw[-20:]
        result = None
        for ev in events:
            if ev.get("role") == "plus":
                result = ev
        failures = []
        if code != 0:
            failures.append(f"bridge exit {code}")
        if not result or not result.get("ok"):
            failures.append("plus did not report ok")
        if result:
            if int(result.get("feedback_bytes") or 0) <= 0:
                failures.append("no bwd_feedback received")
            if int(result.get("mutated_bytes") or 0) <= 0:
                failures.append("no mutated payload")
            if int(result.get("distilled_bytes") or 0) <= 0:
                failures.append("no distilled payload")
            if result.get("gen") != args.gen or result.get("next_gen") != args.gen + 1:
                failures.append("gen did not advance 1 -> 2")
            if result.get("granule_id") != expected_granule:
                failures.append(f"granule mismatch: {result.get('granule_id')}")
            if result.get("peer") != peer:
                failures.append("peer mismatch")
        if not failures:
            break
        print("PLUS_RETRY attempt=%d failures=%s" % (attempt, failures), flush=True)
        result = None
    ok = bool(result) and not failures
    summary = {
        "ok": ok,
        "role": "plus",
        "peer": peer,
        "peer_endpoint_id": peer,
        "minus_host": endpoint_doc.get("host"),
        "result": result,
        "failures": failures if not ok else [],
        "stdout_tail": raw_tail,
        "host": os.environ.get("RUNNER_NAME", os.uname().nodename),
    }
    with open(args.result, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print("PLUS_RESULT " + json.dumps({k: summary[k] for k in ("ok", "peer", "failures")}, separators=(",", ":")))
    if result:
        print("PLUS_DIALECTICA " + json.dumps(result, separators=(",", ":")))
    if args.plus_result_d and ok:
        rc, txt = nostr(args, ["pub", "--d", args.plus_result_d, "--content", "@" + args.result,
                               "--tag", "role=plus", "--tag", "gen=2"], required=False)
        if rc != 0:
            failures.append("plus result nostr publish failed")
            summary["ok"] = False
            summary["failures"] = failures
            with open(args.result, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, indent=2)
    if failures:
        print("PLUS_FAILED: " + "; ".join(failures), file=sys.stderr)
        return 1
    return 0


def nostr(args, argv, required=True):
    proc = subprocess.run(["node", args.nostr_bus] + argv, capture_output=True, text=True,
                          timeout=max(45, args.wait_timeout))
    text = (proc.stdout or "") + (proc.stderr or "")
    print(text.strip(), flush=True)
    if required and proc.returncode != 0:
        raise RuntimeError("nostr bus failed: " + text[-400:])
    return proc.returncode, text


def nostr_wait(args):
    return nostr(args, ["wait", "--d", args.endpoint_d, "--timeout", str(args.wait_timeout),
                        "--lookback", "900", "--where", "role=minus", "--out", args.endpoint_file],
                 required=False)


if __name__ == "__main__":
    sys.exit(main())
