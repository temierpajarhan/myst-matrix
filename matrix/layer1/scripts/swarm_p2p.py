#!/usr/bin/env python3
"""Real two-process P2P test: process A <-> process B over iroh-gossip.

Both processes are separate OS processes with their own iroh keypair and UDP
socket. Process A sends a 128-byte chiral message plus a Biscuit 7.1 token.
Process B must accept a valid envelope, reject a forged or expired token, reject
a stale `gen`, then follow the topic rotation to `gen + 1`.

Run from `matrix/layer1` after `cargo build --release -p bridge_cli`:

    python3 scripts/swarm_p2p.py --bridge target/release/layer1-bridge
"""

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time

FEED = {
    "myst_quality": 1,
    "myst_nat": 1,
    "ocean_alive": 1,
    "rpc_rtt_ms": 120,
    "loss_pct": 1,
    "ttl_left_s": 86400,
}
PCD_DIGEST = "3f" * 32
AUTHORITY_SEED = "11" * 32


class Node:
    """One OS process of the swarm, driven through stdin/stdout JSON lines."""

    def __init__(self, name: str, command: list[str]) -> None:
        self.name = name
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.events: queue.Queue = queue.Queue()
        self.stderr: list[str] = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            print(f"[{self.name}] {line}", flush=True)
            try:
                self.events.put(json.loads(line))
            except ValueError:
                pass

    def _read_stderr(self) -> None:
        for line in self.proc.stderr:
            self.stderr.append(line.rstrip())

    def send(self, text: str) -> None:
        print(f"[{self.name}<-] {text}", flush=True)
        assert self.proc.stdin is not None
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()

    def next_event(self, timeout: float = 120.0) -> dict:
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(f"{self.name}: no event within {timeout:.0f}s")

    def expect(self, predicate, timeout: float = 120.0, what: str = "event") -> dict:
        deadline = time.time() + timeout
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                raise TimeoutError(f"{self.name}: no {what} within {timeout:.0f}s")
            event = self.next_event(remain)
            if predicate(event):
                return event

    def stop(self) -> None:
        try:
            self.send("quit")
        except Exception:
            pass
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def dump_stderr(self) -> None:
        for line in self.stderr[-40:]:
            print(f"[{self.name}!] {line}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", default="target/release/layer1-bridge")
    args = parser.parse_args()
    bridge = os.path.abspath(args.bridge)
    if not os.access(bridge, os.X_OK):
        print(f"bridge is not executable: {bridge}", file=sys.stderr)
        return 2

    feed = json.dumps(FEED, separators=(",", ":"))
    common = [
        "--pcd-digest", PCD_DIGEST,
        "--authority-seed", AUTHORITY_SEED,
        "--feed", feed,
        "--from-node", "nodeA",
    ]

    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        status = "ok" if condition else "FAIL"
        print(f"CHECK {status}: {message}", flush=True)
        if not condition:
            failures.append(message)

    node_a = Node("A", [bridge, "--op", "swarm-node", "--role", "a",
                        "--node-id", "nodeA", "--gen", "1", *common])
    node_b = None
    try:
        ready_a = node_a.expect(lambda e: e.get("event") == "ready", what="ready")
        node_a.send("join 1")

        node_b = Node("B", [bridge, "--op", "swarm-node", "--role", "b",
                            "--node-id", "nodeB", "--gen", "1",
                            "--now", "5000",
                            "--peer", ready_a["endpoint_id"], *common])
        ready_b = node_b.expect(lambda e: e.get("event") == "ready", what="ready")
        joined_a = node_a.expect(lambda e: e.get("event") == "joined", what="join a")
        joined_b = node_b.expect(lambda e: e.get("event") == "joined", what="join b")
        check(ready_a.get("pid") != ready_b.get("pid"),
              "processes A and B are separate OS processes")
        check(joined_a.get("topic") == joined_b.get("topic"), "both processes joined the same topic")

        node_a.send("send 1 valid")
        valid = node_b.expect(lambda e: e.get("event") == "received", what="valid envelope")
        check(valid.get("accepted") is True, "process B accepts the valid envelope")
        check(valid.get("feed_match") is True, "process B recovers feed F via extract_axis2")
        check(valid.get("chiral_bytes") == 128, "the chiral message is 128 bytes")
        check(valid.get("biscuit_bytes", 0) > 0, "the envelope carries a Biscuit token")

        node_a.send("send 1 forged")
        forged = node_b.expect(lambda e: e.get("event") == "received", what="forged token")
        check(forged.get("accepted") is False, "process B rejects a forged Biscuit token")
        check(forged.get("reason") == "biscuit", "forged token is rejected by the signature check")

        node_a.send("send 1 expired")
        expired = node_b.expect(lambda e: e.get("event") == "received", what="expired token")
        check(expired.get("accepted") is False, "process B rejects an expired Biscuit token")
        check(expired.get("reason") == "biscuit", "expired token is rejected by the TTL check")

        # Rotation: B leaves gen 1 first, then both dial the gen+1 topic.
        node_b.send("join 2")
        node_a.send(f"join 2 {ready_b['endpoint_id']}")
        a2 = node_a.expect(lambda e: e.get("event") == "joined" and e.get("gen") == 2,
                           what="join gen 2 on A")
        b2 = node_b.expect(lambda e: e.get("event") == "joined" and e.get("gen") == 2,
                           what="join gen 2 on B")
        check(a2.get("topic") != joined_a.get("topic"), "the gen+1 topic differs from gen 1")
        check(a2.get("topic") == b2.get("topic"), "both processes moved to the same gen+1 topic")
        node_b.expect(lambda e: e.get("event") == "rotated" and e.get("gen") == 2,
                      what="rotation")

        node_a.send("send 2 valid")
        rotated = node_b.expect(lambda e: e.get("event") == "received", what="gen 2 envelope")
        check(rotated.get("accepted") is True, "process B accepts an envelope of gen 2")
        check(rotated.get("gen") == 2, "the accepted envelope carries gen 2")

        # An old-gen record travels on the current topic and must be refused.
        node_a.send("send 2 stale")
        stale = node_b.expect(lambda e: e.get("event") == "received" and e.get("gen") == 1,
                              what="stale generation")
        check(stale.get("accepted") is False, "process B rejects a message from an old gen")
        check(stale.get("reason") == "stale_gen", "old gen is rejected before the gate opens")

        # The old topic is left: a gen 1 envelope must not be delivered.
        node_a.send("send 1 valid")
        old = None
        try:
            old = node_b.expect(lambda e: e.get("event") == "received", timeout=6,
                                what="old topic envelope")
        except TimeoutError:
            pass
        if old is None:
            check(True, "the old gen 1 topic delivers nothing after rotation")
        else:
            check(old.get("accepted") is False, "an old-topic envelope is never accepted")
            check(old.get("reason") == "stale_gen", "old-topic envelope dies on the gen check")

        print(f"P2P OK: pid(A)={ready_a.get('pid')} pid(B)={ready_b.get('pid')} "
              f"endpoint(A)={ready_a.get('endpoint_id')} "
              f"endpoint(B)={ready_b.get('endpoint_id')}", flush=True)
    except Exception as exc:  # noqa: BLE001 - a test driver reports everything
        failures.append(f"driver error: {exc}")
        print(f"DRIVER ERROR: {exc}", file=sys.stderr, flush=True)
    finally:
        node_a.stop()
        if node_b is not None:
            node_b.stop()
        for node in (node_a, node_b):
            if node is not None and failures:
                node.dump_stderr()

    if failures:
        print(f"P2P FAILED: {len(failures)} check(s) failed", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("P2P PASSED: 2 OS processes, iroh-gossip, Biscuit rejections, gen+1 rotation", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
