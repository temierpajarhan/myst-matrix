#!/usr/bin/env python3
"""Direct state transfer between two runners over iroh 1.7.

`serve` runs `layer1-bridge --op iroh-serve`, publishes the iroh EndpointAddr
(endpoint_id) to live nostr:// under a per-run `d` tag, and waits for the
receiver.  `recv` reads the endpoint from nostr://, runs
`layer1-bridge --op iroh-recv`, verifies the archive and unpacks
`state-bundle.age` + `cfc_state.bin` + identity metadata.

The artifact path in the workflow remains as a fallback.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import time


def nostr_bus(path, argv, timeout=180):
    proc = subprocess.run(["node", path] + argv, capture_output=True, text=True,
                          timeout=timeout)
    text = (proc.stdout or "") + (proc.stderr or "")
    print(text.strip(), flush=True)
    return proc.returncode, text


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_serve(args):
    endpoint_file = args.out + ".endpoint.json"
    proc = subprocess.Popen(
        [os.path.abspath(args.bridge), "--op", "iroh-serve", "--file", args.file,
         "--max-bytes", str(args.max_bytes)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    endpoint_id = ""
    endpoint_addr = None
    deadline = time.time() + args.ready_timeout
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            continue
        line = line.strip()
        print("[serve] " + line, flush=True)
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("event") == "ready" and ev.get("endpoint_id"):
            endpoint_id = ev["endpoint_id"]
            endpoint_addr = ev.get("endpoint_addr")
            break
    if not endpoint_id:
        try:
            proc.kill()
        except Exception:
            pass
        err = proc.stderr.read() if proc.stderr else ""
        raise RuntimeError("iroh-serve did not print ready endpoint: " + err[-500:])
    print("IROH_SERVE_READY endpoint_id=" + endpoint_id, flush=True)
    payload = {
        "schema": "iroh-state-endpoint/v1",
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "role": "state-serve",
        "host": os.environ.get("RUNNER_NAME", os.uname().nodename),
        "endpoint_id": endpoint_id,
        "endpoint_addr": endpoint_addr,
        "file": os.path.basename(args.file),
        "bytes": os.path.getsize(args.file),
        "sha256": sha256_file(args.file),
    }
    with open(endpoint_file, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    rc, _ = nostr_bus(args.nostr_bus, [
        "pub", "--d", args.d, "--content", "@" + endpoint_file,
        "--tag", "role=state-serve", "--tag", "run=" + payload["run_id"]])
    if rc != 0:
        try:
            proc.kill()
        except Exception:
            pass
        raise RuntimeError("nostr publish failed for iroh endpoint")
    try:
        proc.wait(timeout=args.serve_timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError("iroh-serve timed out waiting for receiver")
    out_tail = proc.stdout.read() if proc.stdout else ""
    if out_tail.strip():
        print("[serve] " + out_tail.strip()[-1000:], flush=True)
    err = proc.stderr.read() if proc.stderr else ""
    if err:
        print("[serve!] " + err[-1000:], flush=True)
    if proc.returncode != 0:
        raise RuntimeError("iroh-serve failed rc=%s" % proc.returncode)
    summary = {"ok": True, "op": "iroh-serve", "endpoint_id": endpoint_id,
               "bytes": payload["bytes"], "sha256": payload["sha256"],
               "host": payload["host"]}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print("IROH_SERVE_OK " + json.dumps(summary, separators=(",", ":")), flush=True)
    return 0


def safe_extract(archive, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    allowed = {"state-bundle.age", "cfc_state.bin", "nodeA-identity.txt", "pole-a-meta.json"}
    with tarfile.open(archive, "r:gz") as tf:
        members = tf.getmembers()
        names = {m.name.lstrip("./") for m in members}
        missing = allowed - names
        if missing:
            raise RuntimeError("archive missing files: " + ",".join(sorted(missing)))
        for member in members:
            name = member.name.lstrip("./")
            if name not in allowed or not member.isfile():
                continue
            target = os.path.join(out_dir, name)
            with open(target, "wb") as fh:
                src = tf.extractfile(member)
                if src is None:
                    raise RuntimeError("cannot extract " + name)
                fh.write(src.read())
            if name in ("state-bundle.age", "cfc_state.bin"):
                os.chmod(target, 0o600)
    bundle = os.path.join(out_dir, "state-bundle.age")
    with open(bundle, "rb") as fh:
        if not fh.read(30).startswith(b"age-encryption.org"):
            raise RuntimeError("transferred state-bundle.age is not age-encrypted")
    for name in ("state-bundle.age", "cfc_state.bin", "nodeA-identity.txt"):
        if os.path.getsize(os.path.join(out_dir, name)) == 0:
            raise RuntimeError("transferred file is empty: " + name)


def cmd_recv(args):
    endpoint_file = args.out + ".endpoint.json"
    archive = args.out + ".tar.gz"
    failures = []
    for attempt in range(1, args.attempts + 1):
        print("IROH_RECV_ATTEMPT=%d" % attempt, flush=True)
        rc, _ = nostr_bus(args.nostr_bus, [
            "wait", "--d", args.d, "--timeout", str(args.wait_timeout),
            "--lookback", str(args.lookback), "--where", "role=state-serve",
            "--out", endpoint_file])
        if rc != 0:
            failures.append("nostr endpoint not found")
            continue
        try:
            with open(endpoint_file, encoding="utf-8") as fh:
                endpoint = json.load(fh)
        except Exception as exc:
            failures.append("bad endpoint json: %s" % exc)
            continue
        peer = endpoint.get("endpoint_id") or ""
        print("IROH_RECV_PEER=%s host=%s" % (peer, endpoint.get("host")), flush=True)
        if not peer:
            failures.append("no endpoint_id")
            continue
        addr = endpoint.get("endpoint_addr")
        cmd = [os.path.abspath(args.bridge), "--op", "iroh-recv", "--peer", peer,
               "--out", archive, "--max-bytes", str(args.max_bytes)]
        if addr:
            addr_file = args.out + ".addr.json"
            with open(addr_file, "w", encoding="utf-8") as fh:
                json.dump(addr, fh)
            cmd += ["--addr-file", addr_file]
            print("IROH_RECV_ENDPOINT_ADDR " + json.dumps(addr, separators=(",", ":")), flush=True)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=args.recv_timeout)
        except subprocess.TimeoutExpired:
            failures.append("iroh-recv timeout")
            continue
        print((proc.stdout or "").strip(), flush=True)
        if proc.stderr:
            print("[recv!] " + proc.stderr.strip()[-1000:], flush=True)
        if proc.returncode != 0 or not os.path.exists(archive) or os.path.getsize(archive) == 0:
            failures.append("iroh-recv rc=%s" % proc.returncode)
            continue
        digest = sha256_file(archive)
        if endpoint.get("sha256") and digest != endpoint["sha256"]:
            failures.append("sha256 mismatch")
            continue
        try:
            safe_extract(archive, args.out_dir)
        except Exception as exc:
            failures.append("archive check: %s" % exc)
            continue
        summary = {
            "ok": True,
            "op": "iroh-recv",
            "peer_endpoint_id": peer,
            "endpoint_addr_used": bool(addr),
            "sender_host": endpoint.get("host"),
            "bytes": os.path.getsize(archive),
            "sha256": digest,
            "state_bundle_bytes": os.path.getsize(os.path.join(args.out_dir, "state-bundle.age")),
            "cfc_state_bytes": os.path.getsize(os.path.join(args.out_dir, "cfc_state.bin")),
            "host": os.environ.get("RUNNER_NAME", os.uname().nodename),
        }
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
        print("IROH_RECV_OK " + json.dumps(summary, separators=(",", ":")), flush=True)
        return 0
    raise RuntimeError("iroh-recv failed after %d attempts: %s" % (args.attempts, failures[-3:]))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--bridge", required=True)
    common.add_argument("--d", required=True)
    common.add_argument("--out", required=True)
    common.add_argument("--max-bytes", type=int, default=128 * 1024 * 1024)
    common.add_argument("--nostr-bus", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "nostr_bus.mjs"))
    p_serve = sub.add_parser("serve", parents=[common])
    p_serve.add_argument("--file", required=True)
    p_serve.add_argument("--ready-timeout", type=int, default=60)
    p_serve.add_argument("--serve-timeout", type=int, default=600)
    p_recv = sub.add_parser("recv", parents=[common])
    p_recv.add_argument("--out-dir", required=True)
    p_recv.add_argument("--attempts", type=int, default=6)
    p_recv.add_argument("--wait-timeout", type=int, default=120)
    p_recv.add_argument("--lookback", type=int, default=3600)
    p_recv.add_argument("--recv-timeout", type=int, default=180)
    args = ap.parse_args()
    try:
        if args.cmd == "serve":
            return cmd_serve(args)
        return cmd_recv(args)
    except Exception as exc:
        print("IROH_STATE_TRANSFER_FAILED: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
