#!/usr/bin/env python3
"""Deterministic node identity/KDF/config helper for the POSIX entrypoint.

All secrets are derived in RAM from STATE_KEY; nothing is written to disk
except the non-secret-but-sensitive config file (0600) and the bcrypt hash
required by myst's built-in credentials manager.

Commands:
  node-id                    print NODE_ID (env NODE_ID or sha256(STATE_KEY)[:16])
  password keystore|tequilapi  print HMAC_SHA256(STATE_KEY, "<purpose>:<NODE_ID>")[:32]
  write-config <path>        merge ether.client.rpcl2 + tequilapi.auth.* + mmn.api-key
  write-passfile <dir>       write <dir>/nodeui-pass with bcrypt hash of TEQUILAPI_PASS
"""
import hashlib
import hmac
import os
import sys
import tempfile

try:  # Python >= 3.11 (Alpine 3.20 ships 3.12)
    import tomllib
except Exception:  # pragma: no cover - local dev on older Python
    tomllib = None


def state_key() -> str:
    key = os.environ.get("STATE_KEY", "")
    if not key and os.environ.get("STATE_KEY_FILE"):
        with open(os.environ["STATE_KEY_FILE"], "r", encoding="utf-8") as fh:
            key = fh.read().strip()
    if not key and os.environ.get("STATE_KEY_B64"):
        import base64
        key = base64.b64decode(os.environ["STATE_KEY_B64"]).decode("utf-8").strip()
    if not key:
        raise SystemExit("STATE_KEY is required")
    return key


def node_id() -> str:
    explicit = os.environ.get("NODE_ID", "").strip()
    if explicit:
        return explicit
    return hashlib.sha256(state_key().encode("utf-8")).hexdigest()[:16]


def password(purpose: str) -> str:
    """HMAC-SHA256(STATE_KEY, "<purpose>:<NODE_ID>")[:32] -> 32 hex chars."""
    if purpose not in ("keystore", "tequilapi"):
        raise SystemExit(f"unknown purpose: {purpose}")
    msg = f"{purpose}:{node_id()}".encode("utf-8")
    return hmac.new(state_key().encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]


def ocean_key() -> str:
    """OCEAN_PRIVATE_KEY = 0x + HMAC-SHA256(STATE_KEY, "ocean:<NODE_ID>").

    A deterministic self-custody wallet for ocean-node, derived in RAM only.
    An explicit OCEAN_PRIVATE_KEY in the environment wins.
    """
    explicit = os.environ.get("OCEAN_PRIVATE_KEY", "").strip()
    if explicit:
        return explicit if explicit.startswith("0x") else "0x" + explicit
    msg = f"ocean:{node_id()}".encode("utf-8")
    return "0x" + hmac.new(state_key().encode("utf-8"), msg, hashlib.sha256).hexdigest()


def arweave_key() -> str:
    """Ed25519 seed (32 bytes hex) for arweave:// ANS-104 from STATE_KEY."""
    explicit = os.environ.get("ARWEAVE_ED25519_KEY", "").strip()
    if explicit:
        return explicit
    msg = f"arweave:{node_id()}".encode("utf-8")
    return hmac.new(state_key().encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _toml_escape(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _toml_key(k: str) -> str:
    if k and all(c.isalnum() or c in "-_" for c in k):
        return k
    return _toml_escape(k)


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return _toml_escape(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        items = ", ".join(f"{_toml_key(k)} = {_toml_value(x)}" for k, x in v.items())
        return "{ " + items + " }"
    return _toml_escape(str(v))


def _toml_dump(data: dict, prefix: str = "") -> list:
    lines = []
    scalars = []
    tables = []
    for k, v in data.items():
        if v is None:
            continue
        if isinstance(v, dict):
            tables.append((k, v))
        else:
            scalars.append((k, v))
    for k, v in scalars:
        lines.append(f"{_toml_key(k)} = {_toml_value(v)}")
    for k, sub in tables:
        name = f"{prefix}.{_toml_key(k)}" if prefix else _toml_key(k)
        lines.append("")
        lines.append(f"[{name}]")
        lines.extend(_toml_dump(sub, name))
    return lines


def _set_nested(data: dict, dotted: str, value) -> None:
    parts = dotted.lower().split(".")
    cur = data
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    cur[parts[-1]] = value


def write_config(path: str) -> None:
    existing = {}
    if os.path.exists(path) and os.path.getsize(path) > 0:
        if tomllib is None:
            print("WARN: tomllib unavailable; existing user config is not merged", file=sys.stderr)
        else:
            try:
                with open(path, "rb") as fh:
                    existing = tomllib.load(fh)
            except Exception as exc:
                print(f"WARN: could not parse {path}: {exc}; rewriting", file=sys.stderr)
                existing = {}

    rpc = os.environ.get("RPC_PROXY", "").strip()
    if rpc:
        _set_nested(existing, "ether.client.rpcl2", [u.strip() for u in rpc.split(",") if u.strip()])

    username = os.environ.get("TEQUILAPI_USER", "myst").strip() or "myst"
    password_value = os.environ.get("TEQUILAPI_PASS", "")
    _set_nested(existing, "tequilapi.auth.username", username)
    if password_value:
        _set_nested(existing, "tequilapi.auth.password", password_value)

    mmn_key = os.environ.get("MMN_API_KEY", "").strip()
    if mmn_key:
        _set_nested(existing, "mmn.api-key", mmn_key)

    content = "\n".join(_toml_dump(existing)).strip() + "\n"
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".config-", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_passfile(directory: str) -> None:
    """Write bcrypt hash of TEQUILAPI_PASS to <dir>/nodeui-pass.

    myst's credentials manager initializes <data-dir>/nodeui-pass with the
    hard-coded default 'mystberry' when the file is missing. Pre-seeding it
    with our derived password prevents the default password from existing.
    """
    pw = os.environ.get("TEQUILAPI_PASS", "")
    if not pw:
        raise SystemExit("TEQUILAPI_PASS is required")
    try:
        import bcrypt
    except Exception as exc:
        raise SystemExit(f"bcrypt module unavailable: {exc}")
    hashed = bcrypt.hashpw(pw.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("utf-8")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "nodeui-pass")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(hashed)
    os.chmod(path, 0o600)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd = sys.argv[1]
    if cmd == "node-id":
        print(node_id())
    elif cmd == "password":
        if len(sys.argv) < 3:
            raise SystemExit("usage: nodecfg.py password keystore|tequilapi")
        print(password(sys.argv[2]))
    elif cmd == "ocean-key":
        print(ocean_key())
    elif cmd == "arweave-key":
        print(arweave_key())
    elif cmd == "write-config":
        if len(sys.argv) < 3:
            raise SystemExit("usage: nodecfg.py write-config <path>")
        write_config(sys.argv[2])
    elif cmd == "write-passfile":
        if len(sys.argv) < 3:
            raise SystemExit("usage: nodecfg.py write-passfile <dir>")
        write_passfile(sys.argv[2])
    else:
        raise SystemExit(f"unknown command: {cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
