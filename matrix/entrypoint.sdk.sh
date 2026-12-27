#!/bin/sh
# Mysterium SDK client entrypoint (Alpine, POSIX sh).
# Starts the SDK client with --user.token; never waits for :4050 and never
# calls identities register (the SDK client has no TequilAPI).
set -eu

if [ "${PROBE_ONLY:-0}" = "1" ]; then
  export NATS_HOST="${NATS_HOST:-broker.mysterium.network}"
  export STUN_SERVER="${STUN_SERVER:-stun.l.google.com}"
  export STUN_PORT="${STUN_PORT:-19302}"
  exec python3 /opt/matrix/probe.py
fi

TOKEN="${MYST_SDK_TOKEN:-${USER_TOKEN:-${MMN_API_KEY:-}}}"
if [ -z "$TOKEN" ]; then
  printf 'MYST_SDK_TOKEN (user.token) is required\n' >&2
  exit 1
fi

exec /client --user.token="$TOKEN" "$@"
