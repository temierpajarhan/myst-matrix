#!/usr/bin/env python3
"""End-to-end cycle: Layer 0 metrics -> granule state -> meta-capsule -> /pulse.

The test runs the real `layer1-bridge --op swarm-tick` twice with one
`--state-file`, so the second call must report `restored: true` and the same
linear-memory size. It then builds the `meta-capsule/v1` header and sends the
public packet to a local MetaActor stub (same routes and the same
STALE_CLONE_REJECTED 409 rule as `matrix/meta-actor`).

Run from `matrix/layer1` after `cargo build --release -p bridge_cli`:

    python3 scripts/meta_cycle.py --bridge target/release/layer1-bridge \
        --cwasm target/release/cfc_granule.cwasm
"""

import argparse
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = {"myst_quality": 1, "myst_nat": 1, "ocean_alive": 1,
        "rpc_rtt_ms": 120, "loss_pct": 1, "ttl_left_s": 86400}
BAD = {"myst_quality": 0, "myst_nat": 1, "ocean_alive": 0,
       "rpc_rtt_ms": 1500, "loss_pct": 40, "ttl_left_s": 60}


class ActorStub:
    """Local stand-in for the Durable Object: /capsule, /pulse, /health."""

    def __init__(self) -> None:
        self.gen = 1
        self.pulses = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):  # keep the CI log clean
                pass

            def _reply(self, status: int, payload: dict) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802 - http.server API
                if self.path.rstrip("/") == "/capsule":
                    self._reply(200, {"gen": outer.gen, "capsule": None, "pulse": None})
                else:
                    self._reply(404, {"error": "not found"})

            def do_POST(self):  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    self._reply(400, {"error": "invalid json"})
                    return
                path = self.path.rstrip("/")
                incoming = body.get("gen")
                if path == "/capsule":
                    if isinstance(incoming, int) and incoming <= outer.gen:
                        self._reply(409, {"error": "STALE_CLONE_REJECTED",
                                          "current_gen": outer.gen})
                        return
                    if isinstance(incoming, int):
                        outer.gen = incoming
                    self._reply(200, {"ok": True, "gen": outer.gen})
                    return
                if path == "/pulse":
                    if isinstance(incoming, int) and incoming < outer.gen:
                        self._reply(409, {"error": "STALE_CLONE_REJECTED",
                                          "current_gen": outer.gen})
                        return
                    outer.pulses.append(body)
                    self._reply(200, {"ok": True, "gen": outer.gen})
                    return
                self._reply(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", default="target/release/layer1-bridge")
    parser.add_argument("--cwasm", default="target/release/cfc_granule.cwasm")
    args = parser.parse_args()

    bridge = os.path.abspath(args.bridge)
    cwasm = os.path.abspath(args.cwasm)
    for path in (bridge, cwasm):
        if not os.path.isfile(path):
            print(f"missing artifact: {path}", file=sys.stderr)
            return 2

    matrix_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    sys.path.insert(0, matrix_dir)
    import orchestrator  # noqa: E402 - needs the matrix/ directory on sys.path

    failures = []

    def check(condition: bool, message: str, detail=None) -> None:
        print(f"CHECK {'ok' if condition else 'FAIL'}: {message}"
              + (f" ({detail})" if detail is not None else ""), flush=True)
        if not condition:
            failures.append(message)

    workdir = tempfile.mkdtemp(prefix="meta-cycle-")
    state_file = os.path.join(workdir, "cfc_state.bin")

    def tick(metrics: dict, ticks: int = 1) -> dict:
        out = orchestrator.layer1_call(
            "swarm-tick", input=json.dumps(metrics), node_id="node-01",
            cwasm=cwasm, state_file=state_file, ticks=ticks)
        if out is None:
            raise SystemExit("layer1-bridge --op swarm-tick did not answer")
        return out

    first = tick(GOOD)
    check(first.get("mode") == "SILENCE", "healthy metrics give SILENCE", first.get("mode"))
    g1 = first.get("granule") or {}
    check(os.path.isfile(state_file), "swarm-tick wrote cfc_state.bin", state_file)
    check(g1.get("restored") is False, "first tick starts a fresh granule", g1.get("restored"))
    check(g1.get("message_bytes") == 128, "chiral message is 128 bytes", g1.get("message_bytes"))
    memory_before = int(g1.get("memory_bytes") or 0)
    check(memory_before > 0, "linear memory snapshot is not empty", memory_before)

    second = tick(GOOD, ticks=2)
    g2 = second.get("granule") or {}
    check(g2.get("restored") is True, "second tick restores cfc_state.bin", g2.get("restored"))
    check(int(g2.get("memory_bytes") or 0) >= memory_before > 0,
          "restored memory keeps its size", g2.get("memory_bytes"))
    check(g2.get("ticks") == 2, "the restored granule runs two more ticks", g2.get("ticks"))

    handoff = tick(BAD)
    check(handoff.get("mode") == "HANDOFF", "degraded metrics give HANDOFF", handoff.get("mode"))
    check(handoff.get("gen") == 2, "HANDOFF rotates to gen 2", handoff.get("gen"))

    packet = orchestrator.layer1_public_packet(handoff, "node-01")
    check(sorted(packet) == sorted(orchestrator.PUBLIC_PACKET_KEYS),
          "public packet has only whitelisted fields", sorted(packet))
    check(len(packet["pcd_digest"]) == 64, "pcd_digest is a 32-byte hex digest",
          len(packet["pcd_digest"]))
    check(packet["chiral_bytes"] == 128, "packet announces 128 chiral bytes",
          packet["chiral_bytes"])

    capsule = orchestrator.publish_meta_capsule(packet)
    check(capsule.get("schema") == "meta-capsule/v1", "meta-capsule/v1 header is built",
          capsule.get("bytes"))
    check(int(capsule.get("bytes") or 0) < 10_240, "header is inside the Arweave limit",
          capsule.get("bytes"))
    header = json.loads(orchestrator.storage.meta_capsule(
        packet["gen"], packet["pcd_digest"], {},
        {"source": "layer1-granule", "mode": packet["mode"],
         "message_b64": packet["message_b64"],
         "chiral_bytes": packet["chiral_bytes"]}).decode())
    check(header.get("schema") == "meta-capsule/v1", "header decodes with the schema tag",
          header.get("schema"))
    check("message_b64" in header and len(header["message_b64"]) > 0,
          "header carries the 128-byte message")

    with ActorStub() as actor:
        pushed = orchestrator.pulse_meta_actor(packet, actor.url, "", timeout=5)
        check(pushed.get("ok") is True, "MetaActor accepts the packet", pushed.get("status"))
        # Advance the actor to the next generation through the real /capsule route.
        import urllib.request
        body = json.dumps({"gen": packet["gen"] + 1, "capsule": {"gen": packet["gen"] + 1}}).encode()
        req = urllib.request.Request(actor.url + "/capsule", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            check(resp.status == 200, "actor capsule moves to gen+1", resp.status)
        stale = orchestrator.pulse_meta_actor(packet, actor.url, "", timeout=5)
        check(stale.get("ok") is False and stale.get("status") == 409,
              "an old gen pulse is refused with 409", stale.get("status"))
        check(stale.get("stale") is True, "the 409 is reported as a stale clone",
              stale.get("body"))

    if failures:
        print(f"META CYCLE FAILED: {len(failures)} check(s) failed", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("META CYCLE PASSED: cfc_state.bin restored, meta-capsule built, "
          "MetaActor /pulse accepted, stale gen refused with 409", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
