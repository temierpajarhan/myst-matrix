#!/usr/bin/env python3
"""worker-pole-a driver: Pole - of the live dialectica-node over iroh 1.7.

Starts `layer1-bridge --op dialectica-node --role minus` (iroh presets::N0,
swarm_gossip topic rotation), publishes the endpoint id to live nostr://
(kind:30078, d=<endpoint_d>), waits for Pole + from another machine, and
checks the result: ok, 128-granule match, bwd_feedback sent, stale gen-1
rejected by the Casimir Gap.

Because `minus` has a 30 s join window, the driver restarts it and
republishes a fresh endpoint id until Pole + connects (`--attempts`).
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time


class Node:
    def __init__(self, cmd):
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, bufsize=1)
        self.events = queue.Queue()
        self.raw = []
        threading.Thread(target=self._out, daemon=True).start()
        threading.Thread(target=self._err, daemon=True).start()

    def _out(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            self.raw.append(line)
            print("[minus] " + line, flush=True)
            try:
                self.events.put(json.loads(line))
            except ValueError:
                pass

    def _err(self):
        for line in self.proc.stderr:
            print("[minus!] " + line.rstrip(), flush=True)

    def next_event(self, timeout):
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            return None


def nostr(args, argv, required=True):
    env = dict(os.environ)
    proc = subprocess.run(["node", args.nostr_bus] + argv, capture_output=True, text=True,
                          timeout=args.nostr_timeout, env=env)
    text = (proc.stdout or "") + (proc.stderr or "")
    print(text.strip(), flush=True)
    if required and proc.returncode != 0:
        raise RuntimeError("nostr bus failed: " + text[-400:])
    return proc.returncode, text


def run_attempt(args, expected_granule):
    node = Node([os.path.abspath(args.bridge), "--op", "dialectica-node", "--role", "minus",
                 "--text", args.text, "--gen", str(args.gen), "--wasm", os.path.abspath(args.wasm)])
    ready = None
    deadline = time.time() + 60
    while time.time() < deadline:
        ev = node.next_event(5)
        if ev and ev.get("event") == "ready":
            ready = ev
            break
    if not ready:
        try:
            node.proc.kill()
        except Exception:
            pass
        return None, None, ["no ready event"], node.raw
    endpoint = ready["endpoint_id"]
    print("MINUS_ENDPOINT=" + endpoint, flush=True)
    payload = {
        "schema": "pole-endpoint/v1",
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "role": "minus",
        "host": os.environ.get("RUNNER_NAME", os.uname().nodename),
        "endpoint_id": endpoint,
        "gen": args.gen,
        "next_gen": args.gen + 1,
    }
    tmp = args.result + ".endpoint.json"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    nostr(args, ["pub", "--d", args.endpoint_d, "--content", "@" + tmp,
                 "--tag", "role=minus", "--tag", "gen=" + str(args.gen)])
    try:
        node.proc.wait(timeout=args.run_timeout)
    except subprocess.TimeoutExpired:
        node.proc.kill()
    result = None
    while True:
        ev = node.next_event(0.5)
        if ev is None:
            break
        if ev.get("role") == "minus":
            result = ev
    failures = []
    if not result or not result.get("ok"):
        failures.append("minus did not report ok")
    if result:
        if not result.get("stale_rejected"):
            failures.append("stale gen-1 was not rejected")
        if int(result.get("feedback_bytes") or 0) <= 0:
            failures.append("no bwd_feedback sent")
        if result.get("granule_id") != expected_granule:
            failures.append(f"granule mismatch: {result.get('granule_id')}")
        if result.get("next_gen") != args.gen + 1:
            failures.append("gen did not advance to gen+1")
    return endpoint, result, failures, node.raw


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge", required=True)
    ap.add_argument("--wasm", required=True)
    ap.add_argument("--gen", type=int, default=1)
    ap.add_argument("--text", default="swarm-live-flight-gen1")
    ap.add_argument("--endpoint-d", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--nostr-bus", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "nostr_bus.mjs"))
    ap.add_argument("--nostr-timeout", type=int, default=60)
    ap.add_argument("--run-timeout", type=int, default=60)
    ap.add_argument("--attempts", type=int, default=20)
    args = ap.parse_args()
    expected_granule = os.environ.get("EXPECTED_GRANULE", "granule://851812086d292c34a37b0b410fba27062e5e0a40cce5cecd47caa8e668850b81")
    endpoint = ""
    result = None
    failures = []
    raw_tail = []
    for attempt in range(1, args.attempts + 1):
        print("MINUS_ATTEMPT=%d" % attempt, flush=True)
        endpoint, result, failures, raw = run_attempt(args, expected_granule)
        raw_tail = (raw or [])[-20:]
        if not failures:
            break
        print("MINUS_RETRY attempt=%d failures=%s" % (attempt, failures), flush=True)
        result = None
        time.sleep(1)
    summary = {
        "ok": bool(result) and not failures,
        "role": "minus",
        "endpoint_id": endpoint,
        "result": result,
        "failures": failures if not result else failures,
        "stdout_tail": raw_tail,
        "host": os.environ.get("RUNNER_NAME", os.uname().nodename),
    }
    with open(args.result, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print("MINUS_RESULT " + json.dumps({k: summary[k] for k in ("ok", "endpoint_id", "failures")}, separators=(",", ":")))
    if result:
        print("MINUS_DIALECTICA " + json.dumps(result, separators=(",", ":")))
    if not summary["ok"]:
        print("MINUS_FAILED: " + "; ".join(failures or ["no result"]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
