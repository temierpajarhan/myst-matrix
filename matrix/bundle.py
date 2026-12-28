#!/usr/bin/env python3
"""Encrypted state-bundle helper used by entrypoint.sh.

Usage:
  bundle.py pull  -> download + decrypt STATE_URL into TMPFS_DIR
  bundle.py push  -> encrypt + upload TMPFS_DIR to STATE_PUSH_URL
  bundle.py recipient -> print age recipient derived from STATE_KEY
"""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storage  # noqa: E402

STATE_URL = os.environ.get("STATE_URL", "").strip()
STATE_PUSH_URL = os.environ.get("STATE_PUSH_URL", "").strip()
TMPFS_DIR = os.environ.get("TMPFS_DIR", "/var/lib/mysterium-node")
# Linear memory of the CfC / Flow-Lenia granule (`cfc_state-*.bin`). It travels
# inside the same age bundle as the keystore, so a slot keeps its oscillator
# after a migration A -> B.
LAYER1_STATE_DIR = os.environ.get("LAYER1_STATE_DIR", "").strip()
LAYER1_BUNDLE_SUBDIR = ".layer1-state"
# Portable bridge + granule wasm travel with the single state file, so a
# migrated slot keeps its Holonomy even when the worker image is older.
LAYER1_ARTIFACTS = (
    (os.environ.get("LAYER1_BIN_SRC", "/opt/layer1/layer1-bridge"), "layer1-bridge", 0o755),
    (os.environ.get("LAYER1_WASM_SRC", "/opt/layer1/cfc_granule.wasm"), "cfc_granule.wasm", 0o644),
)

EXCLUDES = [
    "./logs",
    "./.keystore_pass",
    "./.tequilapi_pass",
    "./*.age",
    "./*.tmp",
]


def _tar_zstd_pack(src_dir: str, dst_tar_zst: str) -> None:
    try:
        os.remove(dst_tar_zst)
    except FileNotFoundError:
        pass
    cmd = ["tar", "-C", src_dir]
    for pattern in EXCLUDES:
        cmd.append(f"--exclude={pattern}")
    cmd += ["-cf", "-", "."]
    p_tar = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    p_zstd = subprocess.Popen(["zstd", "-q", "-f", "-o", dst_tar_zst], stdin=p_tar.stdout)
    p_tar.stdout.close()
    zstd_rc = p_zstd.wait()
    tar_rc = p_tar.wait()
    if tar_rc != 0 or zstd_rc != 0:
        raise RuntimeError(f"tar/zstd pack failed (tar={tar_rc} zstd={zstd_rc})")


def _tar_zstd_unpack(src_tar_zst: str, dst_dir: str) -> None:
    os.makedirs(dst_dir, exist_ok=True)
    p_zstd = subprocess.Popen(["zstd", "-d", "-c", src_tar_zst], stdout=subprocess.PIPE)
    p_tar = subprocess.Popen(["tar", "-C", dst_dir, "-xf", "-"], stdin=p_zstd.stdout)
    p_zstd.stdout.close()
    tar_rc = p_tar.wait()
    zstd_rc = p_zstd.wait()
    if tar_rc != 0 or zstd_rc != 0:
        raise RuntimeError(f"tar/zstd unpack failed (tar={tar_rc} zstd={zstd_rc})")


def _layer1_state_names(src_dir: str) -> list:
    try:
        names = os.listdir(src_dir)
    except FileNotFoundError:
        return []
    return sorted(name for name in names
                  if name.startswith("cfc_state-") and name.endswith(".bin"))


def _stash_layer1_state() -> None:
    """Copy the granule memory + bridge artifacts into the bundle tree."""
    if not LAYER1_STATE_DIR:
        return
    names = _layer1_state_names(LAYER1_STATE_DIR)
    dest = os.path.join(TMPFS_DIR, LAYER1_BUNDLE_SUBDIR)
    os.makedirs(dest, exist_ok=True)
    count = 0
    for name in names:
        shutil.copyfile(os.path.join(LAYER1_STATE_DIR, name), os.path.join(dest, name))
        count += 1
    for source, target, _mode in LAYER1_ARTIFACTS:
        if source and os.path.isfile(source):
            shutil.copyfile(source, os.path.join(dest, target))
            count += 1
    if count:
        print(f"layer1 state stashed: {count} file(s)", file=sys.stderr)


def _restore_layer1_state() -> None:
    """Copy the granule memory + bridge artifacts out of the bundle tree."""
    if not LAYER1_STATE_DIR:
        return
    src = os.path.join(TMPFS_DIR, LAYER1_BUNDLE_SUBDIR)
    if not os.path.isdir(src):
        return
    names = _layer1_state_names(src)
    os.makedirs(LAYER1_STATE_DIR, exist_ok=True)
    count = 0
    for name in names:
        shutil.copyfile(os.path.join(src, name), os.path.join(LAYER1_STATE_DIR, name))
        count += 1
    for _source, target, mode in LAYER1_ARTIFACTS:
        bundled = os.path.join(src, target)
        if os.path.isfile(bundled):
            dest = os.path.join(LAYER1_STATE_DIR, target)
            shutil.copyfile(bundled, dest)
            os.chmod(dest, mode)
            count += 1
    if count:
        print(f"layer1 state restored: {count} file(s)", file=sys.stderr)


def pull() -> int:
    if not STATE_URL:
        print("STATE_URL is not set; nothing to restore", file=sys.stderr)
        return 0
    identity = storage.resolve_identity()
    fd, enc = tempfile.mkstemp(prefix="state-", suffix=".age")
    os.close(fd)
    fd2, tar_zst = tempfile.mkstemp(prefix="state-", suffix=".tar.zst")
    os.close(fd2)
    try:
        storage.download(STATE_URL, enc)
        storage.decrypt(enc, tar_zst, identity)
        _tar_zstd_unpack(tar_zst, TMPFS_DIR)
        _restore_layer1_state()
        print(f"state restored from {STATE_URL}", file=sys.stderr)
        return 0
    finally:
        for path in (enc, tar_zst):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


def push() -> int:
    if not STATE_PUSH_URL:
        print("STATE_PUSH_URL is not set; nothing to push", file=sys.stderr)
        return 1
    identity = storage.resolve_identity()
    fd, tar_zst = tempfile.mkstemp(prefix="state-", suffix=".tar.zst")
    os.close(fd)
    fd2, enc = tempfile.mkstemp(prefix="state-", suffix=".age")
    os.close(fd2)
    try:
        _stash_layer1_state()
        _tar_zstd_pack(TMPFS_DIR, tar_zst)
        storage.encrypt(tar_zst, enc, identity)
        dest = storage.upload(enc, STATE_PUSH_URL)
        print(f"state pushed to {dest}", file=sys.stderr)
        return 0
    finally:
        for path in (tar_zst, enc):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "pull"
    try:
        if command == "pull":
            sys.exit(pull())
        if command == "push":
            sys.exit(push())
        if command == "recipient":
            print(storage.derive_recipient(storage.resolve_identity()))
            sys.exit(0)
    except Exception as exc:
        print(f"bundle {command} failed: {exc}", file=sys.stderr)
        sys.exit(1)
    print("usage: bundle.py [pull|push|recipient]", file=sys.stderr)
    sys.exit(2)
