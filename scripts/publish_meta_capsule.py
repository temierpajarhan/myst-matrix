#!/usr/bin/env python3
"""Build the live `meta-capsule/v1` header and publish it outside the host.

The capsule carries:
  * `gen`, `pcd_digest`, sanitized `bus_pointers` and the public chiral packet;
  * an age-encrypted gzip snapshot of `cfc_state-<node>.bin`;
  * a safe local `state-bundle-<node>.age` (layer1 state only, no keystore,
    no process is stopped, active myst sessions are untouched);
  * the current Pre-Handoff Settle Guard record (`SETTLE_MIN_MYST`, default 0.1).

It is sent to the local workerd/meta-actor `/capsule` route when present and
published as a kind:30078 event to live nostr:// relays.
"""
import argparse
import base64
import datetime
import gzip
import hashlib
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "matrix"))
import storage  # noqa: E402
import orchestrator  # noqa: E402

DEFAULT_RELAYS = (
    "wss://nos.lol",
    "wss://relay.primal.net",
    "wss://relay.damus.io",
    "wss://relay.snort.social",
    "wss://offchain.pub",
    "wss://nostr.mom",
    "wss://relay.nostr.net",
)


def _bus_pointers(prev_event_id: str = "") -> dict:
    pointers = {}

    def add(name, value):
        value = str(value or "").strip()
        if not value:
            return
        try:
            pointers[name] = storage._clean_pointer(name, value)
        except ValueError:
            pass

    for rel in ("seed/ipfs-cid.txt",):
        path = os.path.join(ROOT, rel)
        if os.path.isfile(path):
            add("ipfs_cid", open(path, encoding="utf-8").read().strip())
    path = os.path.join(ROOT, "seed", "arweave-pointer.txt")
    if os.path.isfile(path):
        add("arweave_tx_id", open(path, encoding="utf-8").read().strip())
    if not prev_event_id:
        state_path = os.path.join(ROOT, "loop", "state.json")
        try:
            state = json.load(open(state_path, encoding="utf-8"))
            prev_event_id = (state.get("metaCapsule") or {}).get("event_id") or ""
        except Exception:
            prev_event_id = ""
    add("nostr_event_id", prev_event_id)
    return pointers


def _layer1_files(state_dir: str) -> list:
    names = []
    for name in sorted(os.listdir(state_dir)):
        if not os.path.isfile(os.path.join(state_dir, name)):
            continue
        if ((name.startswith("cfc_state-") and name.endswith(".bin"))
                or (name.startswith("lineage-") and name.endswith(".json"))
                or (name.startswith("casimir-") and name.endswith(".json"))):
            names.append(name)
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description="Publish meta-capsule/v1 to nostr:// and local workerd")
    ap.add_argument("--node-id", default="")
    ap.add_argument("--state-dir", default=os.path.join(ROOT, "loop", "layer1"))
    ap.add_argument("--tick-json", required=True, help="file with one layer1-bridge swarm-tick JSON output")
    ap.add_argument("--relay", action="append", default=[], help="nostr relay URL (repeatable)")
    ap.add_argument("--nostr-timeout", type=int, default=45)
    ap.add_argument("--out", default="", help="write the full result JSON here")
    ap.add_argument("--content-out", default="", help="write the published capsule content JSON here")
    args = ap.parse_args()

    orchestrator.load_env_file("~/.env")
    orchestrator.load_env_file(os.path.join(ROOT, ".env"))

    with open(args.tick_json, encoding="utf-8") as fh:
        tick = json.load(fh)
    node_id = args.node_id or tick.get("node_id") or ""
    if not node_id:
        print(json.dumps({"ok": False, "error": "node_id is required"}))
        return 1
    packet = orchestrator.layer1_public_packet(tick, node_id)
    state_file = os.path.join(args.state_dir, f"cfc_state-{node_id}.bin")
    if not os.path.isfile(state_file):
        print(json.dumps({"ok": False, "error": f"missing {state_file}"}))
        return 1

    try:
        guard = orchestrator.pre_handoff_settle_guard(trigger=False, timeout=6)
    except Exception as exc:  # noqa: BLE001 - keep the snapshot usable
        guard = {"ok": False, "error": str(exc)[:200]}
    guard_summary = {
        "threshold": guard.get("threshold"),
        "unsettled": guard.get("unsettled"),
        "need_settle": guard.get("need_settle"),
        "pack_bundle": guard.get("pack_bundle"),
        "action": guard.get("action"),
        "triggered": False,
    }

    identity = storage.resolve_identity()
    raw = open(state_file, "rb").read()
    state_sha = hashlib.sha256(raw).hexdigest()

    with tempfile.TemporaryDirectory(prefix="meta-capsule-") as tmp:
        gz_path = os.path.join(tmp, "cfc_state.gz")
        age_path = os.path.join(tmp, "cfc_state.age")
        with gzip.open(gz_path, "wb", compresslevel=9) as fh:
            fh.write(raw)
        storage.encrypt(gz_path, age_path, identity)
        age_bytes = open(age_path, "rb").read()

        # Safe local state-bundle: only the portable layer1 files are copied
        # while myst keeps running. No keystore, no node stop, no session cut.
        bundle_name = f"state-bundle-{node_id}.age"
        bundle_path = os.path.join(args.state_dir, bundle_name)
        tar_path = os.path.join(tmp, "state-bundle.tar.gz")
        with tarfile.open(tar_path, "w:gz") as tar:
            for name in _layer1_files(args.state_dir):
                tar.add(os.path.join(args.state_dir, name), arcname=name)
        enc_bundle = os.path.join(tmp, "state-bundle.age")
        storage.encrypt(tar_path, enc_bundle, identity)
        bundle_bytes = open(enc_bundle, "rb").read()
        tmp_bundle = bundle_path + ".tmp"
        with open(tmp_bundle, "wb") as fh:
            fh.write(bundle_bytes)
        os.replace(tmp_bundle, bundle_path)
        os.chmod(bundle_path, stat.S_IRUSR | stat.S_IWUSR)
        bundle_sha = hashlib.sha256(bundle_bytes).hexdigest()

        pointers = _bus_pointers()
        header_blob = storage.meta_capsule(
            packet["gen"], packet["pcd_digest"], bus_pointers=pointers,
            extra={"source": "layer1-granule", "mode": packet["mode"],
                   "message_b64": packet["message_b64"],
                   "chiral_bytes": packet["chiral_bytes"]},
        )
        doc = json.loads(header_blob.decode("utf-8"))
        doc["cfc_state"] = {
            "file": os.path.basename(state_file), "bytes": len(raw), "sha256": state_sha,
            "encrypted": "age", "encoding": "gzip+age+base64",
            "age_b64": base64.b64encode(age_bytes).decode("ascii"),
        }
        doc["state_bundle"] = {
            "file": bundle_name, "bytes": len(bundle_bytes), "sha256": bundle_sha,
            "encrypted": "age",
        }
        doc["settle_guard"] = guard_summary
        doc["published_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        content = json.dumps(doc, separators=(",", ":"), sort_keys=True)
        content_path = os.path.join(tmp, "content.json")
        with open(content_path, "w", encoding="utf-8") as fh:
            fh.write(content)
        if args.content_out:
            with open(args.content_out, "w", encoding="utf-8") as fh:
                fh.write(content)

        workerd = []
        bases = []
        for base in (os.environ.get("WORKERD_URL", ""), os.environ.get("META_ACTOR_URL", ""),
                     "http://127.0.0.1:8792"):
            base = (base or "").strip().rstrip("/")
            if base and base not in bases:
                bases.append(base)
        body = json.dumps({
            "gen": packet["gen"],
            "capsule": {"schema": "meta-capsule/v1",
                        "blob": base64.b64encode(header_blob).decode("ascii")},
            "bus_pointers": pointers,
            "node_id": node_id,
        }).encode("utf-8")
        for base in bases:
            req = urllib.request.Request(base + "/capsule", data=body, method="POST",
                                         headers={"Content-Type": "application/json",
                                                  "x-node-id": node_id})
            try:
                with urllib.request.urlopen(req, timeout=3) as resp:
                    workerd.append({"url": base, "ok": 200 <= resp.status < 300, "status": resp.status})
            except urllib.error.HTTPError as exc:
                workerd.append({"url": base, "ok": False, "status": exc.code})
            except Exception as exc:  # noqa: BLE001 - local sidecar may be down
                workerd.append({"url": base, "ok": False, "error": str(exc)[:120]})

        relays = args.relay or [r.strip() for r in
                                (os.environ.get("NOSTR_RELAYS") or ",".join(DEFAULT_RELAYS)).split(",")
                                if r.strip()]
        cmd = ["node", os.path.join(ROOT, "matrix", "nostr_bus.mjs"), "pub",
               "--d", f"myst-meta-capsule-{node_id}", "--kind", "30078",
               "--content", "@" + content_path,
               "--tag", f"node={node_id}", "--tag", f"gen={packet['gen']}",
               "--tag", f"pcd={packet['pcd_digest']}", "--tag", "schema=meta-capsule/v1"]
        for relay in relays:
            cmd += ["--relay", relay]
        env = dict(os.environ)
        env["STATE_KEY"] = identity
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, env=env,
                              timeout=args.nostr_timeout)
        pub = {}
        for line in (proc.stdout or "").splitlines():
            if line.startswith("NOSTR_PUB "):
                try:
                    pub = json.loads(line[len("NOSTR_PUB "):])
                except ValueError:
                    pub = {}
        results = pub.get("relays") or []
        relays_ok = sum(1 for item in results if item.get("ok"))
        event_id = pub.get("id") or ""
        out = {
            "ok": bool(event_id and relays_ok >= 2),
            "schema": "meta-capsule/v1",
            "node_id": node_id,
            "gen": packet["gen"],
            "pcd_digest": packet["pcd_digest"],
            "event_id": event_id,
            "pubkey": pub.get("pubkey", ""),
            "d_tag": f"myst-meta-capsule-{node_id}",
            "kind": 30078,
            "relays_ok": relays_ok,
            "relays_total": len(results),
            "relays": results,
            "workerd": workerd,
            "cfc_state": {"file": os.path.basename(state_file), "bytes": len(raw),
                          "sha256": state_sha, "encrypted": "age", "age_bytes": len(age_bytes)},
            "state_bundle": {"file": bundle_name, "path": bundle_path,
                             "bytes": len(bundle_bytes), "sha256": bundle_sha,
                             "encrypted": "age"},
            "settle_guard": guard_summary,
            "content_bytes": len(content),
        }
        if not out["ok"]:
            out["error"] = (proc.stderr or proc.stdout or "nostr publish failed")[:240]
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(out, fh, indent=2)
                fh.write("\n")
        print(json.dumps(out, separators=(",", ":")))
        return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
