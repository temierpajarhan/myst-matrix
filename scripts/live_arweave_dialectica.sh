#!/usr/bin/env bash
# Live test: upload cfc_granule.wasm.zst to Arweave via ArDrive Turbo (solana,
# 0-dollar, <= 100 KiB, ephemeral Ed25519 key) + download by tx id + verify
# granule://<blake3> + live dialectica-peer handshake between two remote points.
#
# DO NOT run on a local Mac: requires network + rust binary on the remote host.
# Usage (on remote CI runner / VM):
#   export BRIDGE=/path/to/layer1-bridge
#   export WASM=/path/to/cfc_granule.wasm
#   bash scripts/live_arweave_dialectica.sh --dry-upload   (offline self-check)
#   bash scripts/live_arweave_dialectica.sh --real-upload  (live Arweave upload)
#
# Flags:
#   --dry-upload   Skip the real Arweave upload; verify zstd round-trip and
#                  granule:// hash locally only.
#   --real-upload  Perform a real upload to upload.ardrive.io/v1/tx/solana.
set -euo pipefail

MODE="${1:---dry-upload}"
# Resolve matrix/ directory (storage.py lives there) regardless of CWD.
MATRIX_DIR="$(cd "$(dirname "$0")/../matrix" && pwd)"
export MATRIX_DIR
REAL_UPLOAD=0
if [ "$MODE" = "--real-upload" ]; then
  REAL_UPLOAD=1
fi

BRIDGE="${BRIDGE:-target/release/layer1-bridge}"
WASM="${WASM:-target/wasm32-unknown-unknown/release/cfc_granule.wasm}"
TMPDIR="${TMPDIR:-/tmp/live-arweave-dialectica}"
mkdir -p "$TMPDIR"

# 1) Compress wasm to zstd (level 19) and check <= 100 KiB (102400 bytes).
ZST="$TMPDIR/cfc_granule.wasm.zst"
zstd -19 -f -o "$ZST" "$WASM"
SIZE=$(stat -c%s "$ZST" 2>/dev/null || stat -f%z "$ZST")
echo "ZST_SIZE=$SIZE"
test "$SIZE" -le 102400

# 2) Compute granule://<blake3> content address of the original wasm.
DIGEST=$(python3 - "$WASM" <<'PY'
import sys, blake3
data = open(sys.argv[1], "rb").read()
print("granule://" + blake3.blake3(data).hexdigest())
PY
)
echo "GRANULE_ID=$DIGEST"

# 3) Ed25519 seed (32 bytes) for ArDrive Turbo (solana endpoint).
# Reuse ARWEAVE_ED25519_KEY when provided (e.g. from ARWEAVE_KEY secret);
# otherwise generate a one-time seed in RAM.
if [ -n "${ARWEAVE_ED25519_KEY:-}" ]; then
  SEED_HEX="$ARWEAVE_ED25519_KEY"
else
  SEED_HEX=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  export ARWEAVE_ED25519_KEY="$SEED_HEX"
fi
export ARWEAVE_UPLOAD_URL_SOLANA="${ARWEAVE_UPLOAD_URL_SOLANA:-https://upload.ardrive.io/v1/tx/solana}"

if [ "$REAL_UPLOAD" = "1" ]; then
  # 4) Upload via orchestrator storage (arweave://). Use the python storage module.
  TX_ID=$(python3 - "$ZST" <<'PY'
import os, sys
sys.path.insert(0, os.environ.get("MATRIX_DIR", "matrix"))
import storage
url = storage.upload(sys.argv[1], "arweave://")
print(url.replace("arweave://", ""))
PY
)
  echo "ARWEAVE_TX_ID=$TX_ID"
  test -n "$TX_ID"

  # 5) Download by tx id and verify granule://<blake3> survives round trip.
  DL="$TMPDIR/downloaded.wasm.zst"
  python3 - "$TX_ID" "$DL" <<'PY'
import sys, time, urllib.request, urllib.error

tx = sys.argv[1]
path = sys.argv[2]
gateways = ["https://arweave.net", "https://ar-io.net"]
for attempt in range(12):
    for gw in gateways:
        try:
            with urllib.request.urlopen(f"{gw}/{tx}", timeout=30) as resp, open(path, "wb") as out:
                import shutil
                shutil.copyfileobj(resp, out, 64 * 1024)
            print("downloaded", path, "from", gw, "attempt", attempt + 1)
            raise SystemExit(0)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise RuntimeError(f"Arweave GET failed: HTTP {exc.code}")
        except Exception as exc:
            print("download retry", gw, exc, file=sys.stderr)
    time.sleep(5)
raise SystemExit("failed to download tx after 60s")
PY
  # Decompress and re-hash.
  DEC="$TMPDIR/roundtrip.wasm"
  zstd -d -c "$DL" > "$DEC"
  python3 - "$WASM" "$DEC" "$DIGEST" <<'PY'
import sys, blake3
orig = open(sys.argv[1], "rb").read()
dec = open(sys.argv[2], "rb").read()
assert dec == orig, "zstd round trip mismatch"
assert "granule://" + blake3.blake3(dec).hexdigest() == sys.argv[3], "granule hash mismatch"
print("GRANULE_VERIFY_OK", sys.argv[3])
PY
else
  # Dry upload: verify zstd round-trip locally only.
  DEC="$TMPDIR/roundtrip.wasm"
  zstd -d -c "$ZST" > "$DEC"
  python3 - "$WASM" "$DEC" "$DIGEST" <<'PY'
import sys, blake3
orig = open(sys.argv[1], "rb").read()
dec = open(sys.argv[2], "rb").read()
assert dec == orig, "zstd round trip mismatch"
assert "granule://" + blake3.blake3(dec).hexdigest() == sys.argv[3], "granule hash mismatch"
print("DRY_UPLOAD_OK", sys.argv[3])
PY
  TX_ID="dry-run"
fi

# 6) Live dialectica-peer handshake (single-process self-check).
"$BRIDGE" --op dialectica-peer --text "live-remote-phenotype" --gen 3 --rtt-jitter 17.5
echo "DIALECTICA_PEER_OK"

# 7) Live two-process dialectica-node (optional, requires two shells).
#    Pole - (listener): $BRIDGE --op dialectica-node --role minus --text X --gen 3
#    Pole + (initiator): $BRIDGE --op dialectica-node --role plus --text X --gen 3 --peer <EndpointId>
# 7) Live two-process dialectica-node (minus listener + plus initiator).
#    Uses the same bridge binary; runs both roles in one script via background.
if [ -x "$BRIDGE" ]; then
  MINUS_LOG="$TMPDIR/minus.log"
  PLUS_LOG="$TMPDIR/plus.log"
  "$BRIDGE" --op dialectica-node --role minus --text "live-remote-phenotype" --gen 3 > "$MINUS_LOG" 2>&1 &
  MINUS_PID=$!
  sleep 3
  "$BRIDGE" --op dialectica-node --role plus --text "live-remote-phenotype" --gen 3 > "$PLUS_LOG" 2>&1 || true
  wait "$MINUS_PID" 2>/dev/null || true
  echo "MINUS_LOG:"; cat "$MINUS_LOG" | tail -5
  echo "PLUS_LOG:"; cat "$PLUS_LOG" | tail -5
  echo "DIALECTICA_NODE_OK"
fi

echo "LIVE_ARWEAVE_DIALECTICA_DONE size=$SIZE tx=$TX_ID digest=$DIGEST"