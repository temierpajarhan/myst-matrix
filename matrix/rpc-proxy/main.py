#!/usr/bin/env python3
"""TLS JSON-RPC proxy with automatic failover between Polygon RPC endpoints.

Node containers import the proxy CA via RPC_PROXY_CA_CERT and talk only to this
proxy over HTTPS. On HTTP 429, 5xx, timeouts, connection errors or provider
"API key disabled" errors the proxy rotates to the next upstream.

Env:
  UPSTREAM_RPCS        comma-separated failover list (preferred)
  UPSTREAM_RPC         single upstream (legacy, appended to the list)
  LISTEN_HOST/PORT     default 0.0.0.0:8443
  TLS_CERT / TLS_KEY   default /certs/cert.pem /certs/key.pem (auto-generated if missing)
  PROXY_AUTH_TOKEN     optional shared secret checked in X-Proxy-Token header
"""
import asyncio
import json
import os
import ssl
import subprocess

from aiohttp import ClientSession, ClientTimeout, web

DEFAULT_UPSTREAMS = [
    "https://polygon-bor-rpc.publicnode.com",
    "https://polygon.drpc.org",
    "https://1rpc.io/matic",
    "https://polygon1.mysterium.network/",
]

def load_upstreams():
    raw = os.environ.get("UPSTREAM_RPCS", "")
    items = [u.strip() for u in raw.split(",") if u.strip()]
    single = os.environ.get("UPSTREAM_RPC", "").strip()
    if single and single not in items:
        items.append(single)
    return items or list(DEFAULT_UPSTREAMS)


UPSTREAMS = load_upstreams()
LISTEN_HOST = os.environ.get("LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8443"))
TLS_CERT = os.environ.get("TLS_CERT", "/certs/cert.pem")
TLS_KEY = os.environ.get("TLS_KEY", "/certs/key.pem")
AUTH_TOKEN = os.environ.get("PROXY_AUTH_TOKEN", "")

TIMEOUT = ClientTimeout(total=20, connect=6, sock_read=15)
FAILOVER_STATUSES = {403, 408, 425, 429, 500, 502, 503, 504}

state = {"active": 0, "failures": {}}


def is_provider_error(body: bytes) -> bool:
    try:
        data = json.loads(body)
    except Exception:
        return False
    err = data.get("error") if isinstance(data, dict) else None
    if not isinstance(err, dict):
        return False
    msg = str(err.get("message", "")).lower()
    return any(s in msg for s in ("api key", "tenant disabled", "rate limit", "too many requests"))


def ordered_upstreams():
    idx = state["active"] % len(UPSTREAMS)
    return UPSTREAMS[idx:] + UPSTREAMS[:idx]


async def health(request):
    return web.json_response({
        "status": "ok",
        "upstreams": UPSTREAMS,
        "active": UPSTREAMS[state["active"] % len(UPSTREAMS)],
        "failures": state["failures"],
    })


async def proxy(request):
    if AUTH_TOKEN and request.headers.get("X-Proxy-Token", "") != AUTH_TOKEN:
        return web.json_response({"error": "unauthorized"}, status=401)
    body = await request.read()
    headers = {"Content-Type": "application/json"}
    if request.headers.get("X-Proxy-Token"):
        headers["X-Proxy-Token"] = request.headers["X-Proxy-Token"]

    errors = []
    for upstream in ordered_upstreams():
        try:
            async with ClientSession(timeout=TIMEOUT) as session:
                async with session.post(upstream, data=body, headers=headers) as resp:
                    data = await resp.read()
                    status = resp.status
            if status in FAILOVER_STATUSES or (status == 200 and is_provider_error(data)):
                state["failures"][upstream] = state["failures"].get(upstream, 0) + 1
                errors.append(f"{upstream}: HTTP {status}")
                continue
            # Success: remember the working upstream.
            state["active"] = UPSTREAMS.index(upstream)
            state["failures"].pop(upstream, None)
            return web.Response(status=status, body=data,
                                content_type="application/json")
        except Exception as exc:
            state["failures"][upstream] = state["failures"].get(upstream, 0) + 1
            errors.append(f"{upstream}: {exc}")
            continue
    return web.json_response({"error": "all upstreams failed", "details": errors}, status=502)


def ensure_tls():
    if os.path.exists(TLS_CERT) and os.path.exists(TLS_KEY):
        return TLS_CERT, TLS_KEY
    cert_dir = os.path.dirname(TLS_CERT) or "/certs"
    os.makedirs(cert_dir, exist_ok=True)
    cmd = [
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", TLS_KEY, "-out", TLS_CERT, "-days", "3650",
        "-subj", "/CN=rpc-proxy",
        "-addext", "subjectAltName=DNS:rpc-proxy,DNS:localhost,IP:127.0.0.1",
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    print(f"generated self-signed TLS cert at {TLS_CERT}", flush=True)
    return TLS_CERT, TLS_KEY


def make_ssl_context():
    cert, key = ensure_tls()
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    return ctx


async def main():
    app = web.Application(client_max_size=2 * 1024 * 1024)
    app.router.add_get("/health", health)
    app.router.add_post("/", proxy)
    app.router.add_post("/rpc", proxy)
    ssl_ctx = make_ssl_context()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, LISTEN_HOST, LISTEN_PORT, ssl_context=ssl_ctx)
    await site.start()
    print(f"rpc-proxy listening on https://{LISTEN_HOST}:{LISTEN_PORT} upstreams={UPSTREAMS}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
