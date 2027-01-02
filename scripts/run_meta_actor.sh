#!/usr/bin/env bash
set -u
ROOT="/Users/temierpajarh/.config/freebuff-desktop/local-projects/cf6a3c54-cb71-43dd-870d-df64b65d18fa"
LOG="/tmp/myst-meta-actor.log"
NODE="/Users/temierpajarh/.local/bin/node"
WRANGLER="$ROOT/matrix/meta-actor/node_modules/wrangler/bin/wrangler.js"
truncate_log() {
  if [[ -f "$LOG" ]]; then
    size=$(stat -f%z "$LOG" 2>/dev/null || echo 0)
    if (( size > 10485760 )); then
      tail -c 5242880 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
    fi
  fi
}
truncate_log
cd "$ROOT/matrix/meta-actor"
"$NODE" "$WRANGLER" dev --local --port 8792 &
WRANGLER_PID=$!
( while kill -0 "$WRANGLER_PID" 2>/dev/null; do
    sleep 60
    truncate_log
  done ) &
TRUNC_PID=$!
wait "$WRANGLER_PID"
status=$?
kill "$TRUNC_PID" 2>/dev/null || true
exit "$status"
