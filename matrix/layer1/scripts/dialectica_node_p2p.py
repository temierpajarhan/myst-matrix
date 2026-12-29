#!/usr/bin/env python3
"""Real two-process networked dialectica-node test over iroh.

Spawns `layer1-bridge --op dialectica-node --role minus` (Pole -) and
`--role plus` (Pole +), connects plus to minus via iroh, exchanges the
distilled payload and bwd_feedback, and checks the stale-gen rejection.

Run from matrix/layer1 after cargo build:
    python3 scripts/dialectica_node_p2p.py --bridge target/release/layer1-bridge
"""
import argparse
import json
import queue
import subprocess
import sys
import threading
import time


class Node:
    def __init__(self, name, command):
        self.name = name
        self.proc = subprocess.Popen(command, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        self.events = queue.Queue()
        self.stderr = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            print(f"[{self.name}] {line}", flush=True)
            try:
                self.events.put(json.loads(line))
            except ValueError:
                pass

    def _read_stderr(self):
        for line in self.proc.stderr:
            self.stderr.append(line.rstrip())

    def next_event(self, timeout=120.0):
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(f"{self.name}: no event within {timeout:.0f}s")

    def wait_exit(self, timeout=120.0):
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def dump_stderr(self):
        for line in self.stderr[-40:]:
            print(f"[{self.name}!] {line}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", default="target/release/layer1-bridge")
    parser.add_argument("--text", default="peer-phenotype")
    parser.add_argument("--gen", type=int, default=3)
    parser.add_argument("--wasm", default=None)
    parser.add_argument("--wasm-minus", default=None)
    parser.add_argument("--wasm-plus", default=None)
    args = parser.parse_args()
    bridge = __import__("os").path.abspath(args.bridge)

    minus_wasm = args.wasm_minus or args.wasm
    minus_cmd = [bridge, "--op", "dialectica-node", "--role", "minus",
                 "--text", args.text, "--gen", str(args.gen)]
    if minus_wasm:
        minus_cmd += ["--wasm", minus_wasm]
    minus = Node("minus", minus_cmd)
    try:
        ready = minus.next_event(60)
        assert ready.get("event") == "ready" and ready.get("role") == "minus"
        endpoint_id = ready["endpoint_id"]
        print(f"MINUS_ENDPOINT={endpoint_id}", flush=True)

        import time as _t
        _t.sleep(2)
        plus_wasm = args.wasm_plus or args.wasm
        plus_cmd = [bridge, "--op", "dialectica-node", "--role", "plus",
                    "--text", args.text, "--gen", str(args.gen),
                    "--peer", endpoint_id]
        if plus_wasm:
            plus_cmd += ["--wasm", plus_wasm]
        plus = Node("plus", plus_cmd)
        plus.wait_exit(45)
        minus.wait_exit(45)

        # Collect plus result
        plus_result = None
        while True:
            try:
                ev = plus.next_event(1)
                if ev.get("role") == "plus":
                    plus_result = ev
            except Exception:
                break
        minus_result = None
        while True:
            try:
                ev = minus.next_event(1)
                if ev.get("role") == "minus":
                    minus_result = ev
            except Exception:
                break

        failures = []
        if not plus_result or not plus_result.get("ok"):
            failures.append("plus did not report ok")
        if not minus_result or not minus_result.get("ok"):
            failures.append("minus did not report ok")
        if plus_result:
            if plus_result.get("feedback_bytes", 0) <= 0:
                failures.append("plus received no bwd_feedback")
            if plus_result.get("mutated_bytes", 0) <= 0:
                failures.append("plus mutated_bytes missing")
        if minus_result:
            if not minus_result.get("stale_rejected"):
                failures.append("minus did not reject stale gen")
            if minus_result.get("feedback_bytes", 0) <= 0:
                failures.append("minus sent no feedback")
        # Check identical granule_id from wasm.
        if plus_result and minus_result:
            if plus_result.get("granule_id") != minus_result.get("granule_id"):
                failures.append("granule_id mismatch: plus=%s minus=%s" % (
                    plus_result.get("granule_id"), minus_result.get("granule_id")))
            else:
                print("GRANULE_MATCH: %s" % plus_result.get("granule_id"), flush=True)

        # Stale-gen rejection: re-run minus? Already checked internally.
        if failures:
            print("DIALECTICA_NODE FAILED:", failures, file=sys.stderr)
            minus.dump_stderr()
            plus.dump_stderr()
            return 1
        print("DIALECTICA_NODE PASSED: 2 OS processes, iroh, bwd_feedback, stale gen rejected", flush=True)
        return 0
    except Exception as exc:
        print(f"DRIVER ERROR: {exc}", file=sys.stderr)
        minus.dump_stderr()
        return 1
    finally:
        try:
            minus.proc.kill()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
