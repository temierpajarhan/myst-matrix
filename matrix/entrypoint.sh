#!/bin/sh
# Full Mysterium node entrypoint. Strictly POSIX sh (Alpine ash compatible).
# Secrets live in RAM only: passwords are derived deterministically with
# HMAC-SHA256(STATE_KEY, "<purpose>:<NODE_ID>")[:32].
set -eu
umask 077

BENEFICIARY="${BENEFICIARY:-0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5}"
STATE_KEY="${STATE_KEY:-}"
if [ -z "$STATE_KEY" ] && [ -n "${STATE_KEY_FILE:-}" ] && [ -f "${STATE_KEY_FILE}" ]; then
  STATE_KEY="$(cat "${STATE_KEY_FILE}")"
fi
if [ -z "$STATE_KEY" ] && [ -n "${STATE_KEY_B64:-}" ]; then
  STATE_KEY="$(printf '%s' "${STATE_KEY_B64}" | base64 -d)"
fi

STATE_URL="${STATE_URL:-}"
STATE_PUSH_URL="${STATE_PUSH_URL:-}"
BENEFICIARY="${BENEFICIARY}"
TEQUILAPI_USER="${TEQUILAPI_USER:-myst}"
IDENTITY_ADDRESS="${IDENTITY_ADDRESS:-}"
RPC_PROXY="${RPC_PROXY:-}"
MMN_API_KEY="${MMN_API_KEY:-}"
ALLOW_FREE_REG_FALLBACK="${ALLOW_FREE_REG_FALLBACK:-0}"
BACKUP_INTERVAL="${BACKUP_INTERVAL:-300}"
TMPFS_DIR="${TMPFS_DIR:-/var/lib/mysterium-node}"
BUNDLE_HELPER="/opt/matrix/bundle.py"
PROBE_HELPER="/opt/matrix/probe.py"
NODE_CFG="/opt/matrix/nodecfg.py"
CONFIG_FILE="$TMPFS_DIR/config-mainnet.toml"
export STATE_KEY TMPFS_DIR

log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }
die() { log "FATAL: $*"; exit 1; }

# ---------- probe-only mode (runs inside candidate, needs no STATE_KEY) ----------
if [ "${PROBE_ONLY:-0}" = "1" ]; then
  export NATS_HOST="${NATS_HOST:-broker.mysterium.network}"
  export STUN_SERVER="${STUN_SERVER:-stun.l.google.com}"
  export STUN_PORT="${STUN_PORT:-19302}"
  export RPC_PROXY="${RPC_PROXY:-}"
  exec python3 "$PROBE_HELPER"
fi

: "${STATE_KEY:?STATE_KEY is required}"

# ---------- NODE_ID + deterministic KDF passwords (RAM only) ----------
NODE_ID="$(STATE_KEY="$STATE_KEY" NODE_ID="${NODE_ID:-}" python3 "$NODE_CFG" node-id)"
export NODE_ID
log "NODE_ID=$NODE_ID"

# ---------- crypto-only contour: ocean-node KDF + Holonomy dirs (RAM only) ----------
CAPSULE_BUS="${CAPSULE_BUS:-iroh-gossip,nostr://,arweave://,skale://CommitAnchor}"
OCEAN_HEALTH_URL="${OCEAN_HEALTH_URL:-http://127.0.0.1:8000}"
OCEAN_PRIVATE_KEY="${OCEAN_PRIVATE_KEY:-$(STATE_KEY="$STATE_KEY" NODE_ID="$NODE_ID" python3 "$NODE_CFG" ocean-key)}"
ARWEAVE_ED25519_KEY="${ARWEAVE_ED25519_KEY:-$(STATE_KEY="$STATE_KEY" NODE_ID="$NODE_ID" python3 "$NODE_CFG" arweave-key)}"
LAYER1_STATE_DIR="${LAYER1_STATE_DIR:-$TMPFS_DIR/layer1}"
OCEAN_DB_DIR="${OCEAN_DB_DIR:-$TMPFS_DIR/ocean-db}"
export OCEAN_PRIVATE_KEY ARWEAVE_ED25519_KEY CAPSULE_BUS OCEAN_HEALTH_URL
log "OCEAN_PRIVATE_KEY derived from STATE_KEY+NODE_ID (RAM); capsule bus: $CAPSULE_BUS"

valid_pass() {
  [ -n "$1" ] && [ "$1" != "mystberry" ] && [ "$1" != "changeme" ] && [ "${#1}" -ge 24 ]
}

KEYSTORE_PASS="${KEYSTORE_PASS:-}"
if ! valid_pass "$KEYSTORE_PASS"; then
  KEYSTORE_PASS="$(STATE_KEY="$STATE_KEY" NODE_ID="$NODE_ID" python3 "$NODE_CFG" password keystore)"
  log "KEYSTORE_PASS derived from STATE_KEY+NODE_ID (RAM)"
else
  log "KEYSTORE_PASS supplied via env"
fi
TEQUILAPI_PASS="${TEQUILAPI_PASS:-}"
if ! valid_pass "$TEQUILAPI_PASS"; then
  TEQUILAPI_PASS="$(STATE_KEY="$STATE_KEY" NODE_ID="$NODE_ID" python3 "$NODE_CFG" password tequilapi)"
  log "TEQUILAPI_PASS derived from STATE_KEY+NODE_ID (RAM)"
else
  log "TEQUILAPI_PASS supplied via env"
fi

# ---------- tmpfs-only state directory ----------
mkdir -p "$TMPFS_DIR"
mkdir -p "$OCEAN_DB_DIR" "$LAYER1_STATE_DIR"
export LAYER1_STATE_DIR OCEAN_DB_DIR
is_tmpfs=0
if grep -q " $TMPFS_DIR tmpfs " /proc/mounts 2>/dev/null; then
  is_tmpfs=1
fi
if [ "$is_tmpfs" = "0" ]; then
  if mount -t tmpfs -o size=256M,mode=0700 tmpfs "$TMPFS_DIR" 2>/dev/null; then
    is_tmpfs=1
  fi
fi
if [ "$is_tmpfs" = "0" ]; then
  if [ "${ALLOW_DISK_STATE:-0}" = "1" ]; then
    log "WARNING: $TMPFS_DIR is not tmpfs (ALLOW_DISK_STATE=1)"
  else
    die "$TMPFS_DIR is not tmpfs; mount with --mount type=tmpfs,destination=$TMPFS_DIR"
  fi
fi

# ---------- restore encrypted state bundle ----------
if [ -n "$STATE_URL" ]; then
  log "restoring state from $STATE_URL"
  if ! STATE_URL="$STATE_URL" STATE_KEY="$STATE_KEY" TMPFS_DIR="$TMPFS_DIR" \
      python3 "$BUNDLE_HELPER" pull; then
    log "restore failed; starting with fresh state"
  fi
fi

# Never keep legacy password files on disk/tmpfs (old versions wrote these).
rm -f "$TMPFS_DIR/.keystore_pass" "$TMPFS_DIR/.tequilapi_pass"

# ---------- TLS trust for rpc-proxy (self-signed CA) ----------
if [ -n "${RPC_PROXY_CA_CERT:-}" ]; then
  mkdir -p /usr/local/share/ca-certificates
  ca_out=/usr/local/share/ca-certificates/rpc-proxy-ca.crt
  if [ -f "$RPC_PROXY_CA_CERT" ]; then
    cp "$RPC_PROXY_CA_CERT" "$ca_out"
  else
    case "$RPC_PROXY_CA_CERT" in
      *"BEGIN CERTIFICATE"*) printf '%s\n' "$RPC_PROXY_CA_CERT" > "$ca_out" ;;
      *) printf '%s' "$RPC_PROXY_CA_CERT" | base64 -d > "$ca_out" 2>/dev/null \
           || printf '%s\n' "$RPC_PROXY_CA_CERT" > "$ca_out" ;;
    esac
  fi
  chmod 644 "$ca_out" 2>/dev/null || true
  if command -v update-ca-certificates >/dev/null 2>&1; then
    update-ca-certificates >/dev/null 2>&1 || log "update-ca-certificates failed"
  fi
  log "rpc-proxy CA installed into system trust store"
fi

# ---------- write user config BEFORE myst starts (rpcl2 + auth password) ----------
if ! STATE_KEY="$STATE_KEY" NODE_ID="$NODE_ID" RPC_PROXY="$RPC_PROXY" \
    TEQUILAPI_USER="$TEQUILAPI_USER" TEQUILAPI_PASS="$TEQUILAPI_PASS" \
    MMN_API_KEY="$MMN_API_KEY" python3 "$NODE_CFG" write-config "$CONFIG_FILE"; then
  die "failed to write $CONFIG_FILE"
fi
log "config written: rpcl2=${RPC_PROXY:-<default>} tequilapi=127.0.0.1:4050"

# Seed nodeui-pass so myst never initializes the default 'mystberry' password.
if STATE_KEY="$STATE_KEY" NODE_ID="$NODE_ID" TEQUILAPI_PASS="$TEQUILAPI_PASS" \
    python3 "$NODE_CFG" write-passfile "$TMPFS_DIR"; then
  log "nodeui-pass seeded with derived TequilAPI password"
else
  log "WARNING: could not seed nodeui-pass (bcrypt missing)"
fi

# ---------- helpers ----------
TEQUILAPI="http://127.0.0.1:4050"

api_health() {
  python3 - <<'PY'
import sys, urllib.request
try:
    with urllib.request.urlopen("http://127.0.0.1:4050/healthcheck", timeout=4) as r:
        sys.exit(0 if r.status == 200 else 1)
except Exception:
    sys.exit(1)
PY
}

ocean_health() {
  OCEAN_HEALTH_URL="$OCEAN_HEALTH_URL" python3 - <<'PY'
import json, os, sys, urllib.request
raw = os.environ.get("OCEAN_HEALTH_URL", "http://127.0.0.1:8000")
bases = [b.strip().rstrip("/") for b in raw.split(",") if b.strip()] or ["http://127.0.0.1:8000"]
keys = ("version", "nodeId", "id", "providerAddress", "software")
for base in bases:
    try:
        with urllib.request.urlopen(base + "/", timeout=4) as r:
            if not (200 <= r.status < 300):
                continue
            body = json.loads(r.read() or b"{}")
        if isinstance(body, dict) and any(k in body for k in keys):
            sys.exit(0)
    except Exception:
        continue
sys.exit(1)
PY
}

# Downloads the `layer1-latest` release into RAM (LAYER1_STATE_DIR) when
# LAYER1_BUNDLE_URL is set: bridge + cfc_granule.wasm + cfc_granule.cwasm.
layer1_download() {
  [ -n "${LAYER1_BUNDLE_URL:-}" ] || return 0
  _dir="$LAYER1_STATE_DIR"
  mkdir -p "$_dir"
  _tgz="/tmp/layer1-release.tar.gz"
  log "downloading layer1 release from $LAYER1_BUNDLE_URL"
  if curl -fsSL --retry 2 --max-time 180 -H "Accept: application/octet-stream" \
      "$LAYER1_BUNDLE_URL" -o "$_tgz"; then
    _rc=0
  else
    _rc=$?
  fi
  if [ "$_rc" = "0" ]; then
    tar -C "$_dir" -xzf "$_tgz" 2>/dev/null || true
    chmod +x "$_dir/layer1-bridge" 2>/dev/null || true
    rm -f "$_tgz"
    log "layer1 release unpacked into $_dir: $(ls "$_dir" 2>/dev/null | tr '\n' ' ')"
  else
    rm -f "$_tgz"
    log "WARNING: layer1 release download failed (curl rc=$_rc): $LAYER1_BUNDLE_URL"
  fi
  # Fallback: use the layer1-bin baked into the image (public, token-free)
  # when the download failed or the archive did not contain the bridge.
  if [ -x /opt/layer1/layer1-bridge ] && [ ! -x "$_dir/layer1-bridge" ]; then
    cp /opt/layer1/layer1-bridge "$_dir/layer1-bridge" 2>/dev/null || true
    cp /opt/layer1/cfc_granule.wasm "$_dir/cfc_granule.wasm" 2>/dev/null || true
    cp /opt/layer1/cfc_granule.cwasm "$_dir/cfc_granule.cwasm" 2>/dev/null || true
    chmod +x "$_dir/layer1-bridge" 2>/dev/null || true
    log "layer1 artifacts copied from /opt/layer1 (baked-in fallback)"
  fi
}

# ---------- Holonomy: layer1-bridge + granule wasm + cfc_state in tmpfs ----------
layer1_bridge_path() {
  for _p in "${LAYER1_BRIDGE:-}" /opt/layer1/layer1-bridge "$LAYER1_STATE_DIR/layer1-bridge"; do
    if [ -n "$_p" ] && [ -x "$_p" ]; then printf '%s' "$_p"; return 0; fi
  done
  return 1
}

holonomy_tick() {
  _bin="$(layer1_bridge_path)" || return 0
  _wasm="${LAYER1_WASM:-$LAYER1_STATE_DIR/cfc_granule.wasm}"
  [ -s "$_wasm" ] || _wasm=/opt/layer1/cfc_granule.wasm
  _cwasm="${LAYER1_CWASM:-$LAYER1_STATE_DIR/cfc_granule.cwasm}"
  [ -s "$_cwasm" ] || _cwasm=/opt/layer1/cfc_granule.cwasm
  _state="$LAYER1_STATE_DIR/cfc_state-$NODE_ID.bin"
  _mq=0; api_health && _mq=1 || true
  _oc=0; ocean_health && _oc=1 || true
  _in="{\"myst_quality\":$_mq,\"myst_nat\":1,\"ocean_alive\":$_oc,\"rpc_rtt_ms\":120,\"loss_pct\":1,\"ttl_left_s\":3600}"
  set -- "$_bin" --op swarm-tick --node-id "$NODE_ID" --input "$_in" --state-file "$_state"
  if [ -s "$_cwasm" ]; then set -- "$@" --cwasm "$_cwasm"; fi
  if [ -s "$_wasm" ]; then set -- "$@" --wasm "$_wasm"; fi
  _out="$("$@" 2>>"$TMPFS_DIR/layer1-bridge.log" || true)"
  [ -n "$_out" ] || return 0
  printf '%s\n' "$_out" >> "$TMPFS_DIR/layer1-ticks.jsonl"
  _ev="$(LAYER1_JSON="$_out" python3 - <<'PY'
import json, os, sys
try:
    data = json.loads(os.environ.get("LAYER1_JSON", "{}"))
except Exception:
    sys.exit(0)
if not (data.get("emit") or data.get("mode") == "HANDOFF"):
    sys.exit(0)
message = (data.get("granule") or {}).get("message_b64", "")
record = {
    "event": "holonomy_shift",
    "node_id": os.environ.get("NODE_ID", ""),
    "gen": data.get("gen"),
    "mode": data.get("mode"),
    "pcd_digest": data.get("pcd_digest") or data.get("committed") or "",
    "chiral_bytes": 128,
    "message_b64": message,
    "bus": [item for item in os.environ.get("CAPSULE_BUS", "").split(",") if item],
}
out = os.path.join(os.environ.get("TMPFS_DIR", "."), "holonomy-outbox.jsonl")
with open(out, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(record, separators=(",", ":")) + "\n")
print("%s gen=%s digest=%s chiral=128 bus=%s" % (
    record["mode"], record["gen"], record["pcd_digest"][:16], ",".join(record["bus"])))
PY
)"
  if [ -n "$_ev" ]; then log "layer1 holonomy: $_ev"; fi
  return 0
}

wait_health() {
  _i=0
  while [ "$_i" -lt 60 ]; do
    if api_health; then return 0; fi
    if [ -n "${MYST_PID:-}" ] && ! kill -0 "$MYST_PID" 2>/dev/null; then
      log "myst exited before TequilAPI became healthy"
      return 1
    fi
    sleep 2
    _i=$((_i + 1))
  done
  log "TequilAPI healthcheck timeout"
  return 1
}

# Checks that rpc-proxy answers a real JSON-RPC eth_chainId over TLS.
rpc_check() {
  RPC_PROXY="$RPC_PROXY" python3 - <<'PY'
import json, os, sys, urllib.request
base = os.environ.get("RPC_PROXY", "").strip()
if not base:
    sys.exit(0)
payload = json.dumps({"jsonrpc": "2.0", "method": "eth_chainId", "params": [], "id": 1}).encode()
candidates = [base.rstrip("/") + "/", base.rstrip("/") + "/rpc", base]
seen = set()
for url in candidates:
    if url in seen:
        continue
    seen.add(url)
    try:
        req = urllib.request.Request(url, data=payload,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        result = body.get("result") if isinstance(body, dict) else None
        if isinstance(result, str) and result.startswith("0x"):
            print(f"rpc-proxy ok: chainId={result} via {url}", file=sys.stderr)
            sys.exit(0)
    except Exception as exc:
        print(f"rpc-proxy attempt {url} failed: {exc}", file=sys.stderr)
sys.exit(1)
PY
}

wait_rpc() {
  [ -n "$RPC_PROXY" ] || return 0
  _i=0
  while [ "$_i" -lt 20 ]; do
    if rpc_check 2>/dev/null; then return 0; fi
    sleep 3
    _i=$((_i + 1))
  done
  return 1
}

# Creates/selects identity and unlocks it with KEYSTORE_PASS. Prints identity on success.
ensure_identity() {
  KEYSTORE_PASS="$KEYSTORE_PASS" IDENTITY_ADDRESS="$IDENTITY_ADDRESS" TEQUILAPI="$TEQUILAPI" \
  python3 - <<'PY'
import json, os, sys, urllib.request, urllib.error
base = os.environ["TEQUILAPI"]
want = os.environ.get("IDENTITY_ADDRESS", "").strip()
pw = os.environ["KEYSTORE_PASS"]

def call(method, path, data=None, timeout=30):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(base + path, data=body,
                                 headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw) if raw else {}
        except Exception:
            payload = {"raw": raw.decode("utf-8", "replace")[:200]}
        return exc.code, payload

def list_ids():
    status, body = call("GET", "/identities")
    if status != 200:
        return []
    ids = body.get("identities") if isinstance(body, dict) else body
    out = []
    for item in ids or []:
        if isinstance(item, dict) and item.get("id"):
            out.append(item["id"])
        elif isinstance(item, str):
            out.append(item)
    return out

ident = want or next(iter(list_ids()), "")
if not ident:
    status, body = call("POST", "/identities", {"passphrase": pw}, timeout=60)
    if status not in (200, 201) or not isinstance(body, dict) or not body.get("id"):
        print(f"identity create failed: status={status} body={body}", file=sys.stderr)
        sys.exit(1)
    ident = body["id"]
    print(f"created identity {ident}", file=sys.stderr)

# 202 = accepted (unlock queued / already in progress); 403 = wrong passphrase.
status, body = call("PUT", f"/identities/{ident}/unlock", {"passphrase": pw})
if status not in (200, 202, 204):
    print(f"unlock failed for {ident}: status={status} body={body}", file=sys.stderr)
    sys.exit(1)
print(f"identity {ident} unlocked", file=sys.stderr)
print(ident)
PY
}

# Returns 0 if identity is registered on-chain, 1 otherwise.
is_registered() {
  IDENTITY_ADDRESS="$1" TEQUILAPI="$TEQUILAPI" python3 - <<'PY'
import json, os, sys, urllib.request, urllib.error
base = os.environ["TEQUILAPI"]
ident = os.environ["IDENTITY_ADDRESS"]
try:
    with urllib.request.urlopen(f"{base}/identities/{ident}/registration", timeout=15) as r:
        body = json.loads(r.read() or b"{}")
    sys.exit(0 if body.get("registered") else 1)
except Exception as exc:
    print(f"registration status error: {exc}", file=sys.stderr)
    sys.exit(1)
PY
}

# Registers identity with BENEFICIARY.
# Exit codes: 0 = accepted (200/202), 42 = FREE_REG_LIMIT (free subsidy limit /
# IP filter rejection), 1 = any other failure (safe to retry).
register_identity() {
  IDENTITY_ADDRESS="$1" BENEFICIARY="$BENEFICIARY" TEQUILAPI="$TEQUILAPI" python3 - <<'PY'
import json, os, sys, urllib.request, urllib.error
base = os.environ["TEQUILAPI"]
ident = os.environ["IDENTITY_ADDRESS"]
benef = os.environ["BENEFICIARY"]
FREE_REG_PATTERNS = (
    "free", "subsid", "eligib", "limit", "quota", "exceeded", "insufficient",
    "not enough", "not allowed", "forbidden", "blocked", "rejected",
    "ip filter", "ip address", "already registered", "rate limit",
)
payload = json.dumps({"beneficiary": benef}).encode()
req = urllib.request.Request(f"{base}/identities/{ident}/register", data=payload,
                             headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req, timeout=90) as r:
        print(f"register accepted: HTTP {r.status}", file=sys.stderr)
        sys.exit(0 if r.status in (200, 202) else 1)
except urllib.error.HTTPError as exc:
    raw = exc.read().decode("utf-8", "replace")
    low = raw.lower()
    print(f"register failed: HTTP {exc.code} {raw[:500]}", file=sys.stderr)
    in_progress = exc.code == 422 and ("in progress" in low or "progress" in low)
    if not in_progress and (exc.code in (402, 429) or any(p in low for p in FREE_REG_PATTERNS)):
        print(f"FREE_REG_LIMIT: registration rejected: HTTP {exc.code} {raw[:300]}", file=sys.stderr)
        sys.exit(42)
    sys.exit(1)
except Exception as exc:
    print(f"register error: {exc}", file=sys.stderr)
    sys.exit(1)
PY
}

# Verifies real payout binding: on-chain /identities/<id>/beneficiary and
# /identities/<id>/beneficiary-status (+ myst cli fallback).
verify_beneficiary() {
  IDENTITY_ADDRESS="$1" BENEFICIARY="$BENEFICIARY" TEQUILAPI="$TEQUILAPI" python3 - <<'PY'
import json, os, subprocess, sys, urllib.request, urllib.error
base = os.environ["TEQUILAPI"]
ident = os.environ["IDENTITY_ADDRESS"]
want = os.environ["BENEFICIARY"].lower()

def get_json(path):
    try:
        with urllib.request.urlopen(base + path, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except Exception:
        return 0, {}

matched = False
ZERO = "0x" + "0" * 40
status, body = get_json(f"/identities/{ident}/beneficiary")
current = str(body.get("beneficiary", "")) if isinstance(body, dict) else ""
if current.lower() == want:
    print(f"beneficiary bound on-chain: {current}", file=sys.stderr)
    matched = True
elif current.lower() == ZERO:
    # Local Keystore cache can be 0x000..0 until the on-chain registry syncs.
    # This is NOT a conflict: rely on beneficiary-status and registration below.
    print("beneficiary=0x000..0 (on-chain registry not synced yet); using status endpoints",
          file=sys.stderr)

status2, changes = get_json(f"/identities/{ident}/beneficiary-status")
state = str(changes.get("state", "")).lower() if isinstance(changes, dict) else ""
change_to = str(changes.get("change_to", "")).lower() if isinstance(changes, dict) else ""
err = changes.get("error", "") if isinstance(changes, dict) else ""
print(f"beneficiary-status: http={status2} state={state!r} change_to={change_to!r} error={err!r}",
      file=sys.stderr)
if not matched and state == "completed" and change_to == want and not err:
    print("beneficiary change completed on-chain", file=sys.stderr)
    matched = True
if state == "pending" and change_to == want:
    print("beneficiary change pending on-chain", file=sys.stderr)

# Context only: a registered identity is already usable for payout status checks.
reg_http, reg = get_json(f"/identities/{ident}/registration")
reg_state = str(reg.get("status", "")).lower() if isinstance(reg, dict) else ""
print(f"registration: http={reg_http} status={reg_state!r}", file=sys.stderr)

if not matched:
    # Fallback: myst cli identities beneficiary-status <id>
    try:
        out = subprocess.run(
            ["myst", "cli", "--tequilapi.address", "127.0.0.1", "--tequilapi.port", "4050",
             "identities", "beneficiary-status", ident],
            capture_output=True, text=True, timeout=30)
        cli_out = (out.stdout or "") + (out.stderr or "")
        for token in cli_out.replace("\n", " ").split():
            if token.lower().strip(",.") == want:
                print("beneficiary bound (myst cli)", file=sys.stderr)
                matched = True
                break
        if not matched:
            print(f"myst cli beneficiary-status: {cli_out.strip()[:300]}", file=sys.stderr)
    except Exception as exc:
        print(f"myst cli fallback unavailable: {exc}", file=sys.stderr)

print("beneficiary confirmed" if matched else "beneficiary unconfirmed (will re-check with backoff)",
      file=sys.stderr)
sys.exit(0 if matched else 1)
PY
}

# Asks the node to change the payout address (async on-chain tx).
request_beneficiary_change() {
  [ -n "$BENEFICIARY" ] || return 1
  IDENTITY_ADDRESS="$1" BENEFICIARY="$BENEFICIARY" TEQUILAPI="$TEQUILAPI" python3 - <<'PY'
import json, os, sys, urllib.request, urllib.error
base = os.environ["TEQUILAPI"]
ident = os.environ["IDENTITY_ADDRESS"]
payload = json.dumps({"beneficiary": os.environ["BENEFICIARY"]}).encode()
req = urllib.request.Request(f"{base}/identities/{ident}/beneficiary", data=payload,
                             headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        print(f"beneficiary change request accepted: HTTP {r.status}", file=sys.stderr)
        sys.exit(0 if r.status in (200, 202) else 1)
except urllib.error.HTTPError as exc:
    print(f"beneficiary change failed: HTTP {exc.code} {exc.read().decode('utf-8','replace')[:300]}", file=sys.stderr)
except Exception as exc:
    print(f"beneficiary change error: {exc}", file=sys.stderr)
sys.exit(1)
PY
}

set_mmn() {
  [ -n "$MMN_API_KEY" ] || return 0
  MMN_API_KEY="$MMN_API_KEY" TEQUILAPI="$TEQUILAPI" python3 - <<'PY'
import json, os, sys, urllib.request, urllib.error
base = os.environ["TEQUILAPI"]
key = os.environ["MMN_API_KEY"]
payload = json.dumps({"api_key": key}).encode()
req = urllib.request.Request(base + "/mmn/api-key", data=payload,
                             headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        print(f"mmn api-key set: HTTP {r.status}", file=sys.stderr)
        sys.exit(0)
except urllib.error.HTTPError as exc:
    print(f"mmn set failed: HTTP {exc.code} {exc.read().decode('utf-8','replace')[:300]}", file=sys.stderr)
    sys.exit(1)
except Exception as exc:
    print(f"mmn set error: {exc}", file=sys.stderr)
    sys.exit(1)
PY
}

push_state() {
  _reason="$1"
  if [ -z "$STATE_PUSH_URL" ]; then
    log "STATE_PUSH_URL unset; skip push ($_reason)"
    return 0
  fi
  _attempt=1
  while [ "$_attempt" -le 3 ]; do
    if STATE_URL="$STATE_URL" STATE_PUSH_URL="$STATE_PUSH_URL" STATE_KEY="$STATE_KEY" \
        TMPFS_DIR="$TMPFS_DIR" python3 "$BUNDLE_HELPER" push >/dev/null 2>&1; then
      log "state-bundle pushed ($_reason)"
      return 0
    fi
    log "state-bundle push failed ($_reason) attempt $_attempt"
    _attempt=$((_attempt + 1))
    sleep 2
  done
  if [ -n "${GEMINI_API_KEY:-}" ] && [ -f /opt/matrix/gemini_advisor.py ]; then
    python3 /opt/matrix/gemini_advisor.py "state-bundle push failed after 3 attempts ($_reason)" \
      /opt/matrix/bundle.py >/dev/null 2>&1 || true
  fi
  return 1
}

# Dynamic MYST_SERVICES profile selection (Block 2).
select_myst_services() {
  if [ -n "${MYST_SERVICES:-}" ]; then
    echo "$MYST_SERVICES"
    return
  fi
  _nat="${NAT_MODE:-full_cone}"
  _jitter="${RTT_JITTER_MS:-0}"
  _loss="${UDP_LOSS_PCT:-0}"
  _safe="${MYST_SAFE_EXIT:-0}"
  _net_admin="${HAS_NET_ADMIN:-1}"
  _split="${SPLIT_SOCKET:-0}"
  _supported="${MYST_SUPPORTED_SERVICES:-}"
  if [ -z "$_supported" ]; then
    _mb="${MYST_BIN:-}"
    [ -n "$_mb" ] && [ -x "$_mb" ] || _mb="$(command -v myst 2>/dev/null || true)"
    _help=""
    [ -n "$_mb" ] && _help="$("$_mb" service --help 2>&1 || true)"
    _supported=""
    for _cand in scraping data_transfer dvpn wireguard monitoring quic_scraping vless openvpn; do
      case "$_help" in
        *"$_cand"*) if [ -z "$_supported" ]; then _supported="$_cand"; else _supported="$_supported,$_cand"; fi ;;
      esac
    done
    [ -n "$_supported" ] || _supported="scraping,data_transfer,dvpn,wireguard,monitoring"
    if [ -n "$_help" ]; then
      case "$_help" in
        *quic_scraping*) log "myst supports quic_scraping (UDP-degradation failover available)" ;;
      esac
      case "$_help" in
        *vless*) log "myst supports vless (UDP-degradation failover available)" ;;
      esac
      case "$_help" in
        *openvpn*) log "myst supports openvpn (UDP-degradation failover available)" ;;
      esac
    fi
  fi
  _high=0
  case "$_safe" in 1|true|yes) _high=1 ;; esac
  if awk "BEGIN{exit !($_jitter > 50 || $_loss >= 5)}" 2>/dev/null; then _high=1; fi
  case "$_net_admin" in 0|false|no) _full=0 ;; *)
    if [ "$_nat" = "full_cone" ] || [ "$_split" = "1" ] || [ "$_split" = "true" ]; then _full=1; else _full=0; fi ;;
  esac
  if [ "$_high" = "1" ]; then _full=0; fi
  if [ "$_full" = "1" ]; then
    _order="scraping data_transfer dvpn wireguard monitoring"
  elif [ "$_high" = "1" ]; then
    # UDP degradation: prefer TCP/QUIC-framed protocols when the binary has them.
    _order="scraping data_transfer monitoring quic_scraping vless openvpn"
  else
    _order="scraping data_transfer monitoring"
  fi
  _out=""
  for _svc in $_order; do
    case ",$_supported," in
      *,$_svc,*) if [ -z "$_out" ]; then _out="$_svc"; else _out="$_out,$_svc"; fi ;;
    esac
  done
  echo "$_out"
}

MYST_SERVICES="$(select_myst_services)"
export MYST_SERVICES
log "MYST_SERVICES=$MYST_SERVICES"

launch_myst() {
  MYST_BIN="${MYST_BIN:-/usr/bin/myst}"
  [ -x "$MYST_BIN" ] || MYST_BIN="$(command -v myst)"
  cd "$TMPFS_DIR"
  # myst 1.43.8 has no --agreed-terms-and-conditions flag any more; passing it
  # makes the daemon print usage and exit, so the flag must stay out.
  set -- \
    --tequilapi.address=127.0.0.1 \
    --tequilapi.port=4050 \
    --config-dir="$TMPFS_DIR" \
    --data-dir="$TMPFS_DIR" \
    --log-dir="$TMPFS_DIR/logs" \
    --firewall.protected.networks=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8,100.64.0.0/10,169.254.0.0/16 \
    --udp.ports=23000:23029
  # myst 1.43.8 removed --payment.price-*; pass market prices only when
  # the binary defines them, so the daemon never exits on an unknown flag.
  _myst_help="$("$MYST_BIN" --help 2>&1 || true)"
  case "$_myst_help" in
    *--payment.price-gib*)
      set -- "$@" \
        --payment.price-gib="${MYST_PRICE_GIB:-0.1}" \
        --payment.price-hour="${MYST_PRICE_HOUR:-6e-05}"
      log "market prices: giB=${MYST_PRICE_GIB:-0.1} hour=${MYST_PRICE_HOUR:-6e-05}" ;;
    *)
      log "myst has no --payment.price-* flags; using built-in pricing" ;;
  esac
  # Competitive Hermes / DNS headstart flags only when the binary knows them.
  case "$_myst_help" in
    *--payments.hermes.promise.threshold*)
      set -- "$@" --payments.hermes.promise.threshold="${MYST_HERMES_PROMISE_THRESHOLD:-0.1}" ;;
  esac
  case "$_myst_help" in
    *--dns-resolution-headstart*)
      set -- "$@" --dns-resolution-headstart="${MYST_DNS_HEADSTART:-1500ms}" ;;
  esac
  # Double encapsulation (WireGuard inside the split-socket tunnel): MTU 1280.
  if [ "${SPLIT_SOCKET:-0}" = "1" ] || [ "${NAT_MODE:-full_cone}" != "full_cone" ]; then
    case "$_myst_help" in
      *--wireguard.mtu*)
        set -- "$@" --wireguard.mtu="${MYST_WIREGUARD_MTU:-1280}"
        log "wireguard.mtu=${MYST_WIREGUARD_MTU:-1280} (split-socket double encapsulation)" ;;
      *)
        log "myst has no --wireguard.mtu flag; split-socket MTU stays default" ;;
    esac
  fi
  if [ -n "$RPC_PROXY" ]; then
    set -- "$@" --ether.client.rpcl2="$RPC_PROXY"
  fi
  OS_DIR_DATA="$TMPFS_DIR" OS_DIR_CONFIG="$TMPFS_DIR" "$MYST_BIN" "$@" daemon &
  MYST_PID=$!
  log "myst started pid=$MYST_PID"
}

NEED_UNLOCK=1
NEED_REGISTER=1
NEED_BENEFICIARY=1
REGISTER_ACCEPTED=0
BENEFICIARY_REQUESTED=0
# Bounded re-checks: a node must never hang forever on a zero/unconfirmed
# beneficiary. After the cap the node keeps running and payout stays as set
# in the Node UI.
BENEFICIARY_RETRIES=0
BENEFICIARY_MAX_RETRIES="${BENEFICIARY_MAX_RETRIES:-40}"
MMN_SET=0
FREE_REG_BLOCKED=0

init_node() {
  if [ "$NEED_UNLOCK" = "1" ]; then
    if ! IDENTITY_ADDRESS="$(ensure_identity)"; then
      log "identity init failed; will retry"
      return 1
    fi
    NEED_UNLOCK=0
    # Immediate checkpoint right after confirmed unlock.
    push_state "post-unlock" || true
  fi

  if [ "$NEED_REGISTER" = "1" ]; then
    if [ "$FREE_REG_BLOCKED" = "1" ]; then
      # FREE_REG_LIMIT was already reported; do not loop register, keep myst.db
      # clean for a graceful stop/handoff and let the orchestrator switch the slot.
      return 0
    fi
    if is_registered "$IDENTITY_ADDRESS"; then
      log "identity $IDENTITY_ADDRESS already registered"
      NEED_REGISTER=0
    elif [ "$REGISTER_ACCEPTED" = "1" ]; then
      log "registration accepted earlier; waiting for on-chain confirmation"
    else
      if [ -n "$RPC_PROXY" ]; then
        if ! wait_rpc; then
          log "rpc-proxy unhealthy; skipping register (prevents myst.db InProgress lock)"
          return 2
        fi
      fi
      if register_identity "$IDENTITY_ADDRESS"; then
        _reg_rc=0
      else
        _reg_rc=$?
      fi
      if [ "$_reg_rc" = "0" ]; then
        REGISTER_ACCEPTED=1
        # Immediate checkpoint right after accepted registration.
        push_state "post-register" || true
      elif [ "$_reg_rc" = "42" ]; then
        if [ "$ALLOW_FREE_REG_FALLBACK" = "1" ]; then
          FREE_REG_BLOCKED=1
          log "FREE_REG_LIMIT: registration rejected by free subsidy limit / IP filter; signaling orchestrator to switch slot"
          _ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
          printf '%s FREE_REG_LIMIT\n' "$_ts" > "$TMPFS_DIR/free_reg_limit" 2>/dev/null || true
          push_state "free-reg-limit" || true
          return 0
        fi
        log "FREE_REG_LIMIT: registration limit hit (ALLOW_FREE_REG_FALLBACK=0); will retry"
        return 2
      else
        log "registration not accepted yet; will retry"
        return 2
      fi
    fi
  fi

  # Verify real payout binding via /beneficiary-status + /beneficiary (not /identities).
  if [ "$NEED_BENEFICIARY" = "1" ] && { [ "$NEED_REGISTER" = "0" ] || [ "$REGISTER_ACCEPTED" = "1" ]; }; then
    if [ -n "$RPC_PROXY" ] && ! rpc_check 2>/dev/null; then
      log "rpc-proxy unhealthy; skipping beneficiary verification"
      return 2
    fi
    if verify_beneficiary "$IDENTITY_ADDRESS"; then
      log "beneficiary verified: $BENEFICIARY"
      NEED_BENEFICIARY=0
      BENEFICIARY_RETRIES=0
      push_state "post-beneficiary" || true
    else
      BENEFICIARY_RETRIES=$((BENEFICIARY_RETRIES + 1))
      if [ "$BENEFICIARY_RETRIES" -ge "$BENEFICIARY_MAX_RETRIES" ]; then
        log "beneficiary not confirmed after $BENEFICIARY_RETRIES checks; stop blocking and keep serving"
        printf 'BENEFICIARY_UNCONFIRMED\n' > "$TMPFS_DIR/beneficiary_unconfirmed" 2>/dev/null || true
        NEED_BENEFICIARY=0
        BENEFICIARY_RETRIES=0
      elif [ "$BENEFICIARY_REQUESTED" = "0" ] && [ "$NEED_REGISTER" = "0" ]; then
        if request_beneficiary_change "$IDENTITY_ADDRESS"; then
          BENEFICIARY_REQUESTED=1
        fi
      else
        log "beneficiary not confirmed yet; will re-verify (attempt $BENEFICIARY_RETRIES/$BENEFICIARY_MAX_RETRIES)"
      fi
    fi
  fi

  if [ "$MMN_SET" = "0" ] && [ -n "$MMN_API_KEY" ] && [ "$NEED_UNLOCK" = "0" ] \
      && { [ "$REGISTER_ACCEPTED" = "1" ] || [ "$NEED_REGISTER" = "0" ]; }; then
    if set_mmn; then
      MMN_SET=1
    else
      log "mmn api-key not set; will retry next cycle"
    fi
  fi
  return 0
}

active_client_sessions() {
  TEQUILAPI="$TEQUILAPI" TEQUILAPI_USER="${TEQUILAPI_USER:-myst}" TEQUILAPI_PASS="${TEQUILAPI_PASS:-}" python3 - <<'PY'
import base64, json, os, urllib.request
base = os.environ.get("TEQUILAPI", "http://127.0.0.1:4050").rstrip("/")
user = os.environ.get("TEQUILAPI_USER", "myst")
pw = os.environ.get("TEQUILAPI_PASS", "")
headers = {}
if pw:
    token = base64.b64encode(f"{user}:{pw}".encode()).decode()
    headers["Authorization"] = f"Basic {token}"
n = 0
try:
    req = urllib.request.Request(base + "/sessions", headers=headers)
    with urllib.request.urlopen(req, timeout=3) as r:
        data = json.loads(r.read() or b"{}")
    sessions = data.get("sessions") if isinstance(data, dict) else data
    if isinstance(sessions, list):
        active = [s for s in sessions if isinstance(s, dict) and
                  str(s.get("status", "")).lower() in ("active", "connected", "running")]
        n = len(active) if active else 0
        if not any(isinstance(s, dict) and "status" in s for s in sessions):
            n = len(sessions)
except Exception:
    n = 0
print(n)
PY
}

SLEEP_PID=""
sleep_interruptible() {
  sleep "$1" &
  SLEEP_PID=$!
  wait "$SLEEP_PID" 2>/dev/null || true
  SLEEP_PID=""
}

# Pre-Handoff Hermes Settle Guard: manually claim unsettled earnings from
# SETTLE_MIN_MYST (0.1 MYST, no protocol minimum) to the beneficiary before
# the host stops; always pack fresh myst.db + keystore.
pre_handoff_settle_guard() {
  TEQUILAPI="$TEQUILAPI" TEQUILAPI_USER="${TEQUILAPI_USER:-myst}" TEQUILAPI_PASS="${TEQUILAPI_PASS:-}" \
  SETTLE_MIN_MYST="${SETTLE_MIN_MYST:-${SETTLE_THRESHOLD_MYST:-0.1}}" python3 - <<'PY'
import base64, json, os, urllib.request
base = os.environ.get("TEQUILAPI", "http://127.0.0.1:4050").rstrip("/")
headers = {}
pw = os.environ.get("TEQUILAPI_PASS", "")
if pw:
    token = base64.b64encode((os.environ.get("TEQUILAPI_USER", "myst") + ":" + pw).encode()).decode()
    headers["Authorization"] = "Basic " + token
threshold = max(0.0, float(os.environ.get("SETTLE_MIN_MYST", "0.1")))
def get(path, timeout=4):
    try:
        req = urllib.request.Request(base + path, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except Exception:
        return None
def amount(value, tokens=None):
    if isinstance(tokens, dict):
        if tokens.get("wei") not in (None, ""):
            return float(tokens["wei"]) / 1e18
        for key in ("ether", "human", "myst"):
            if tokens.get(key) not in (None, ""):
                return float(tokens[key])
    try:
        val = float(value)
    except (TypeError, ValueError):
        return 0.0
    return val / 1e18 if abs(val) >= 1000000.0 else val
data = get("/transactor/settle/history")
if data is None:
    print(json.dumps({"ok": False, "unsettled": 0.0, "threshold": threshold,
                      "error": "history_unreachable"}))
    raise SystemExit(0)
entries = data.get("items") or data.get("history") or data.get("data") if isinstance(data, dict) else data
if not isinstance(entries, list):
    entries = []
if isinstance(data, dict) and data.get("unsettled") is not None:
    unsettled = amount(data.get("unsettled"), data.get("unsettled_tokens"))
elif isinstance(data, dict) and data.get("unsettled_balance") is not None:
    unsettled = amount(data.get("unsettled_balance"))
else:
    unsettled = 0.0
for item in entries:
    if isinstance(item, dict) and str(item.get("status", "")).lower() in ("pending", "unsettled"):
        unsettled += amount(item.get("amount", 0.0), item.get("amount_tokens"))
provider_id = os.environ.get("MYST_PROVIDER_ID", "")
hermes_id = os.environ.get("MYST_HERMES_ID", "")
per_hermes = None
if (not isinstance(data, dict) or (data.get("unsettled") is None and data.get("unsettled_balance") is None)):
    ids = get("/identities")
    items = ids.get("identities") if isinstance(ids, dict) else ids
    if isinstance(items, list) and items:
        first = items[0]
        pid = first.get("id") if isinstance(first, dict) else first
        if isinstance(pid, str) and pid:
            provider_id = provider_id or pid
            detail = get("/identities/" + pid)
            if isinstance(detail, dict):
                provider_id = detail.get("id") or provider_id
                hermes_id = hermes_id or detail.get("hermes_id") or ""
                tokens = detail.get("earnings_tokens") or {}
                if tokens:
                    unsettled = amount(tokens.get("wei"), tokens)
                elif detail.get("earnings") is not None:
                    unsettled = amount(detail.get("earnings"))
                eph = detail.get("earnings_per_hermes") or {}
                if isinstance(eph, dict) and eph:
                    def _eph_amount(e):
                        if not isinstance(e, dict):
                            return 0.0
                        v = e.get("earnings_tokens") or e.get("earnings")
                        if isinstance(v, dict):
                            return amount(v.get("wei"), v)
                        return amount(v)
                    chosen = eph.get(hermes_id) if hermes_id in eph else max(eph.values(), key=_eph_amount)
                    if isinstance(chosen, dict):
                        v = chosen.get("earnings_tokens") or chosen.get("earnings")
                        if isinstance(v, dict):
                            per_hermes = amount(v.get("wei"), v)
                        elif v is not None:
                            per_hermes = amount(v)
                        if per_hermes is not None:
                            unsettled = per_hermes
fees = get("/transactor/fees")
settlement_fee = 0.0
if isinstance(fees, dict):
    ft = fees.get("settlement_tokens") or {}
    if ft:
        settlement_fee = amount(ft.get("wei"), ft)
    elif fees.get("settlement") is not None:
        settlement_fee = amount(fees.get("settlement"))
min_required = max(threshold, 2.0 * settlement_fee)
need = unsettled > min_required if per_hermes is not None else unsettled >= threshold
triggered = False
post_status = 0
post_body = ""
if need:
    # myst 1.43.10 SettleRequest: provider_id + hermes_ids array
    # (the old scalar hermes_id field is deprecated).
    body = {"provider_id": provider_id}
    if hermes_id:
        body["hermes_ids"] = [hermes_id]
    try:
        post = urllib.request.Request(base + "/transactor/settle/async",
                                      data=json.dumps(body).encode(), method="POST",
                                      headers=dict(headers, **{"Content-Type": "application/json"}))
        with urllib.request.urlopen(post, timeout=10) as resp:
            post_status = resp.status
            triggered = 200 <= resp.status < 300
            raw = resp.read() if hasattr(resp, "read") else b""
            post_body = raw.decode("utf-8", "replace")[:300] if isinstance(raw, (bytes, bytearray)) else str(raw or "")[:300]
    except urllib.error.HTTPError as exc:
        post_status = exc.code
        try:
            post_body = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            post_body = ""
    except Exception as exc:
        post_body = str(exc)[:300]
print(json.dumps({"ok": True, "unsettled": round(unsettled, 9), "threshold": threshold,
                  "settlement_fee": round(settlement_fee, 9),
                  "min_required": round(min_required, 9),
                  "earnings_per_hermes": round(per_hermes, 9) if per_hermes is not None else None,
                  "need_settle": need, "triggered": triggered,
                  "post_status": post_status, "post_body": post_body,
                  "provider_id": provider_id, "hermes_id": hermes_id,
                  "settle_endpoint": "/transactor/settle/async",
                  "action": "settle_then_pack" if need else "pack_myst_db_below_threshold"}))
PY
}

# Useful Layer-1 idle work for Oracle Always Free quotas (<20% idle -> reclaim).
idle_keepalive_task() {
  holonomy_tick || true
  log "idle keepalive: Layer 1 useful task (rlnc/dgm/cfc) while active_sessions=0"
}

cleanup() {
  trap - TERM INT
  log "SIGTERM/SIGINT received; graceful shutdown"
  pre_handoff_settle_guard | sed 's/^/PRE_HANDOFF_SETTLE_GUARD=/' >&2 || true
  if [ -n "$SLEEP_PID" ]; then
    kill "$SLEEP_PID" 2>/dev/null || true
  fi
  if [ -n "${HOLONOMY_PID:-}" ]; then
    kill "$HOLONOMY_PID" 2>/dev/null || true
  fi
  if [ -n "${MYST_PID:-}" ] && kill -0 "$MYST_PID" 2>/dev/null; then
    kill -TERM "$MYST_PID" 2>/dev/null || true
    _i=0
    while [ "$_i" -lt 10 ]; do
      if ! kill -0 "$MYST_PID" 2>/dev/null; then break; fi
      sleep 1
      _i=$((_i + 1))
    done
    if kill -0 "$MYST_PID" 2>/dev/null; then
      log "myst did not exit in time; sending KILL"
      kill -KILL "$MYST_PID" 2>/dev/null || true
    fi
  fi
  if [ -n "${MYST_PID:-}" ]; then
    wait "$MYST_PID" 2>/dev/null || true
  fi
  # BoltDB (myst.db) is closed on graceful myst exit; give the FS a moment.
  sleep 2
  sync 2>/dev/null || true
  push_state "final" || log "final push failed"
  log "shutdown complete"
  exit 0
}
trap cleanup TERM INT

# ---------- Holonomy loop (layer1-bridge + granule in tmpfs) ----------
HOLONOMY_PID=""
if [ "${HOLONOMY_DISABLE:-0}" != "1" ] \
    && { layer1_bridge_path >/dev/null 2>&1 || [ -n "${LAYER1_BUNDLE_URL:-}" ]; }; then
  (
    layer1_download || true
    while true; do
      holonomy_tick || true
      sleep "${HOLONOMY_INTERVAL:-60}"
    done
  ) &
  HOLONOMY_PID=$!
  log "holonomy loop started pid=$HOLONOMY_PID"
fi

# ---------- start ----------
launch_myst
if wait_health; then
  init_node || true
fi

PUSH_TIMER=0
IDLE_TIMER=0
while true; do
  sleep_interruptible 15

  if ! kill -0 "$MYST_PID" 2>/dev/null; then
    log "myst process exited; restarting"
    wait "$MYST_PID" 2>/dev/null || true
    NEED_UNLOCK=1
    NEED_REGISTER=1
    NEED_BENEFICIARY=1
    REGISTER_ACCEPTED=0
    BENEFICIARY_REQUESTED=0
    MMN_SET=0
    launch_myst
    if wait_health; then
      init_node || true
    fi
  fi

  if [ "$NEED_UNLOCK" = "1" ] || [ "$NEED_REGISTER" = "1" ] || [ "$NEED_BENEFICIARY" = "1" ] \
      || { [ -n "$MMN_API_KEY" ] && [ "$MMN_SET" = "0" ]; }; then
    if api_health; then
      init_node || true
    fi
  fi

  PUSH_TIMER=$((PUSH_TIMER + 15))
  IDLE_TIMER=$((IDLE_TIMER + 15))
  _active_sessions="$(active_client_sessions 2>/dev/null || echo 0)"
  case "$_active_sessions" in ''|*[!0-9]*) _active_sessions=0 ;; esac
  if [ "${_active_sessions:-0}" -gt 0 ]; then
    # Proof of Silence: myst gets 100% of the channel while clients are on.
    IDLE_TIMER=0
    if [ "$PUSH_TIMER" -ge "$BACKUP_INTERVAL" ]; then
      log "QoS: active client sessions ($_active_sessions); deferring state-bundle push"
    fi
  else
    if [ "$PUSH_TIMER" -ge "$BACKUP_INTERVAL" ]; then
      push_state "periodic" || true
      PUSH_TIMER=0
    fi
    if [ "$IDLE_TIMER" -ge "${ORACLE_KEEPALIVE_INTERVAL:-120}" ]; then
      idle_keepalive_task
      IDLE_TIMER=0
    fi
  fi
done
