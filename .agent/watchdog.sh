#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENT="$ROOT/.agent"
if [[ -f "$AGENT/STOP" ]]; then
  echo "STOP present; exiting"
  exit 0
fi
LOCK="$AGENT/run.lock"
if [[ -f "$LOCK" ]]; then
  pid="$(sed -n 's/^pid=//p' "$LOCK" 2>/dev/null || true)"
  if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
    echo "lock active: $pid"
    exit 0
  fi
fi
echo "pid=$$" > "$LOCK"
echo "timestamp=$(date -u +%FT%TZ)" >> "$LOCK"
python3 "$AGENT/SENSORS.py" >> "$AGENT/runner.log" 2>&1 || true
python3 "$AGENT/verify.py" >> "$AGENT/runner.log" 2>&1 || true
rm -f "$LOCK"
echo "watchdog tick done"
