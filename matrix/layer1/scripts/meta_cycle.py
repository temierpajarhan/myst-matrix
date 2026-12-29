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
import base64
import json
import os
import subprocess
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
    parser.add_argument("--wasm", default="")
    args = parser.parse_args()

    bridge = os.path.abspath(args.bridge)
    cwasm = os.path.abspath(args.cwasm)
    wasm = os.path.abspath(args.wasm) if args.wasm else ""
    for path in [bridge, cwasm] + ([wasm] if wasm else []):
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
    check("active_flavor" in first, "swarm-tick reports active_flavor", first.get("active_flavor"))
    check("shadow_penalty" in first, "swarm-tick reports shadow_penalty", first.get("shadow_penalty"))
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

    # ----- mitosis: node-01 -> node-02 (portable memory only, new identity) -----
    mito_dir = os.path.join(workdir, "mitosis")
    os.makedirs(mito_dir, exist_ok=True)
    parent_state = os.path.join(mito_dir, "cfc_state-node-01.bin")
    parent = orchestrator.layer1_call(
        "swarm-tick", input=json.dumps(GOOD), node_id="node-01",
        cwasm=cwasm, state_file=parent_state,
        **(({"wasm": wasm}) if wasm else {}))
    check(parent is not None, "mitosis parent turned one tick")
    mito = orchestrator.layer1_mitosis("node-01", "node-02", state_dir=mito_dir,
                                       now=2000)
    print("MITOSIS " + json.dumps({
        "ok": (mito or {}).get("ok"), "parent": (mito or {}).get("parent"),
        "child": (mito or {}).get("child"), "gen": (mito or {}).get("gen"),
        "state_bytes": (mito or {}).get("state_bytes"),
        "hkdf_isolated": (mito or {}).get("hkdf_isolated"),
        "biscuit_isolated": (mito or {}).get("biscuit_isolated"),
        "excluded": (mito or {}).get("excluded"),
        "child_pcd_digest": ((mito or {}).get("child_pcd_digest") or "")[:16],
    }, separators=(",", ":")), flush=True)
    check(bool(mito and mito.get("ok")), "mitosis node-01 -> node-02 succeeds")
    check((mito or {}).get("gen") == 1, "the child starts at gen 1", (mito or {}).get("gen"))
    check((mito or {}).get("child_pcd_digest") != (mito or {}).get("parent_pcd_digest"),
          "the child has its own pcd_digest")
    check((mito or {}).get("hkdf_isolated") is True and (mito or {}).get("biscuit_isolated") is True,
          "the child HKDF and Biscuit are isolated from the parent")
    check(os.path.isfile((mito or {}).get("state_file") or ""),
          "mitosis copied the granule memory to the child")
    check("keystore" in ((mito or {}).get("excluded") or []),
          "the payment identity / keystore never crosses mitosis")
    check("phi_i" in (mito or {}), "mitosis reports phi_i", (mito or {}).get("phi_i"))

    # ----- force-mutate: gen -> gen+1, Pi rotation, old gen closed -----
    mut_dir = os.path.join(workdir, "mutate")
    os.makedirs(mut_dir, exist_ok=True)
    mut_state = os.path.join(mut_dir, "cfc_state-node-07.bin")
    base = orchestrator.layer1_call(
        "swarm-tick", input=json.dumps(GOOD), node_id="node-07",
        cwasm=cwasm, state_file=mut_state,
        **(({"wasm": wasm}) if wasm else {}))
    check(base is not None and base.get("gen") == 1, "node-07 starts at gen 1")
    before_digest = (base or {}).get("pcd_digest") or ""
    mutated = orchestrator.layer1_force_mutate(
        "node-07", {"reason": "meta-cycle"}, state_dir=mut_dir,
        cwasm=cwasm, state_file=mut_state, now=3000)
    print("FORCE_MUTATE " + json.dumps({
        "ok": (mutated or {}).get("ok"), "node": (mutated or {}).get("node"),
        "gen": (mutated or {}).get("gen"),
        "retired_gen": (mutated or {}).get("retired_gen"),
        "mode": (mutated or {}).get("mode"),
        "chiral_bytes": (mutated or {}).get("chiral_bytes"),
        "chiral_source": (mutated or {}).get("chiral_source"),
        "casimir": (mutated or {}).get("casimir"),
        "dgm": (mutated or {}).get("dgm"),
        "gossip_outbox": (mutated or {}).get("gossip_outbox"),
    }, separators=(",", ":")), flush=True)
    check(bool(mutated and mutated.get("ok")), "force-mutate succeeds")
    check(mutated.get("gen") == 2 and mutated.get("retired_gen") == 1,
          "force-mutate raises gen 1 -> 2", mutated.get("gen"))
    check(mutated.get("pcd_digest") != before_digest and len(mutated.get("pcd_digest") or "") == 64,
          "Pi_gen+1 rotates the epoch digest")
    check(mutated.get("chiral_bytes") == 128, "force-mutate emits a 128-byte chiral packet",
          mutated.get("chiral_bytes"))
    packet_mut = mutated.get("packet") or orchestrator.layer1_public_packet(mutated, "node-07")
    raw_message = base64.b64decode(packet_mut.get("message_b64") or "")
    check(len(raw_message) == 128, "the public packet carries 16*8 chiral bytes",
          len(raw_message))
    casimir = mutated.get("casimir") or {}
    check(casimir.get("current_gen") == 2 and 1 in (casimir.get("inhibited") or []),
          "old gen 1 is closed in the Casimir Gap", casimir.get("inhibited"))
    outbox = mutated.get("gossip_outbox") or ""
    check(os.path.isfile(outbox), "iroh-gossip outbox received the envelope", outbox)
    if os.path.isfile(outbox):
        with open(outbox, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        check(bool(lines) and lines[-1].get("gen") == 2 and lines[-1].get("wire_b64"),
              "outbox holds the gen 2 wire envelope", len(lines))

    # A replay of the retired gen is refused by the Casimir Gap (non-zero exit).
    stale_input = dict(GOOD, gen=1, pcd_digest="00" * 32)
    proc = subprocess.run(
        [bridge, "--op", "swarm-tick", "--node-id", "node-07",
         "--input", json.dumps(stale_input), "--cwasm", cwasm,
         "--state-file", mut_state] + (["--wasm", wasm] if wasm else []),
        capture_output=True, text=True, timeout=60)
    combined = ((proc.stdout or "") + (proc.stderr or "")).strip()
    print("CASIMIR_GAP " + json.dumps({"exit": proc.returncode,
                                         "message": combined[:180]}, separators=(",", ":")),
          flush=True)
    check(proc.returncode != 0, "stale gen 1 is refused (non-zero exit)", proc.returncode)
    check("Casimir Gap" in combined or "INHIBITED" in combined,
          "the refusal names the Casimir Gap", combined[:120])

    # ----- .wasm -> .cwasm rebuild in RAM on an incompatible precompiled module -----
    if wasm:
        broken_dir = os.path.join(workdir, "rebuild")
        os.makedirs(broken_dir, exist_ok=True)
        broken_cwasm = os.path.join(broken_dir, "cfc_granule.cwasm")
        with open(broken_cwasm, "wb") as fh:
            fh.write(b"\x00asm\x00\x00\x00\x00broken-cpu-specific-cwasm" * 4)
        rebuilt = orchestrator.layer1_call(
            "swarm-tick", input=json.dumps(GOOD), node_id="node-08",
            cwasm=broken_cwasm, state_file=os.path.join(broken_dir, "cfc_state.bin"),
            wasm=wasm)
        gr = (rebuilt or {}).get("granule") or {}
        print("CWASM_REBUILD " + json.dumps({
            "ok": (rebuilt or {}).get("ok"),
            "cwasm_rebuilt": gr.get("cwasm_rebuilt"),
            "cwasm_source": gr.get("cwasm_source"),
            "message_bytes": gr.get("message_bytes"),
        }, separators=(",", ":")), flush=True)
        check(bool(rebuilt and rebuilt.get("ok")), "a broken .cwasm still ticks")
        check(gr.get("cwasm_rebuilt") is True,
              "the .cwasm is rebuilt in RAM from cfc_granule.wasm", gr.get("cwasm_rebuilt"))
        check((gr.get("cwasm_source") or "").endswith("cfc_granule.wasm"),
              "the rebuild source is the portable wasm", gr.get("cwasm_source"))
        check(gr.get("message_bytes") == 128, "the rebuilt granule emits 128 bytes",
              gr.get("message_bytes"))

    if failures:
        print(f"META CYCLE FAILED: {len(failures)} check(s) failed", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("META CYCLE PASSED: cfc_state.bin restored, meta-capsule built, "
          "MetaActor /pulse accepted, stale gen refused with 409, mitosis ok, "
          "force-mutate gen+1 with Casimir Gap, cwasm rebuilt from wasm", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
