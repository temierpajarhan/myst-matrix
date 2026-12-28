#!/usr/bin/env python3
"""Pre-flight probe that runs INSIDE a candidate node (container, VM or Akash lease).

Checks:
  * external IP / hoster info
  * UDP/STUN traversal
  * NATS broker reachability (broker.mysterium.network:4222)
  * rpc-proxy reachability with a real JSON-RPC eth_chainId over TLS

Prints JSON to stdout. Exit 0 if pass, 1 if fail.
"""
import base64
import datetime
import json
import os
import socket
import struct
import sys
import tempfile
import urllib.request

STUN_SERVER = os.environ.get("STUN_SERVER", "stun.l.google.com")
STUN_PORT = int(os.environ.get("STUN_PORT", "19302"))
NATS_HOST = os.environ.get("NATS_HOST", "broker.mysterium.network")
NATS_PORT = int(os.environ.get("NATS_PORT", "4222"))
RPC_PROXY = os.environ.get("RPC_PROXY", "").strip()
RPC_PROXY_CA_CERT = os.environ.get("RPC_PROXY_CA_CERT", "").strip()
OCEAN_HEALTH_URL = os.environ.get("OCEAN_HEALTH_URL", "http://127.0.0.1:8000").strip()
TIMEOUT = float(os.environ.get("PROBE_TIMEOUT", "10"))


def _ssl_context():
    """Use system CA store plus optional RPC_PROXY_CA_CERT (path/PEM/base64 PEM)."""
    import ssl
    ctx = ssl.create_default_context()
    ca = RPC_PROXY_CA_CERT
    if not ca:
        return ctx
    if os.path.exists(ca):
        ctx.load_verify_locations(cafile=ca)
        return ctx
    data = ca
    if "BEGIN CERTIFICATE" not in data:
        try:
            data = base64.b64decode(data).decode("utf-8")
        except Exception:
            pass
    fd, path = tempfile.mkstemp(prefix="probe-ca-", suffix=".pem")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
        ctx.load_verify_locations(cafile=path)
    finally:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    return ctx


def stun_binding(server: str, port: int, timeout: float = TIMEOUT) -> bool:
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        txid = os.urandom(12)
        msg = struct.pack("!HHI", 0x0001, 0x0000, 0x2112A442) + txid
        sock.sendto(msg, (server, port))
        data, _ = sock.recvfrom(2048)
        if len(data) < 20:
            return False
        msg_type, _length, magic, rx_txid = struct.unpack("!HHI12s", data[:20])
        return msg_type == 0x0101 and magic == 0x2112A442 and rx_txid == txid
    except Exception:
        return False
    finally:
        if sock is not None:
            sock.close()


def tcp_ping(host: str, port: int, timeout: float = TIMEOUT) -> bool:
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
        return True
    except Exception:
        return False


def ip_info() -> dict:
    out = {"ip": None, "isp": None, "org": None, "country": None, "hosting": None, "proxy": None}
    try:
        with urllib.request.urlopen(
            "http://ip-api.com/json/?fields=status,query,isp,org,country,hosting,proxy",
            timeout=TIMEOUT,
        ) as resp:
            data = json.loads(resp.read())
        out["ip"] = data.get("query")
        out["isp"] = data.get("isp")
        out["org"] = data.get("org")
        out["country"] = data.get("country")
        out["hosting"] = data.get("hosting")
        out["proxy"] = data.get("proxy")
    except Exception:
        try:
            with urllib.request.urlopen("https://api.ipify.org", timeout=TIMEOUT) as resp:
                out["ip"] = resp.read().decode("utf-8", "replace").strip()
        except Exception:
            pass
    return out


def rpc_chain_id(url: str):
    """POST eth_chainId; return hex chain id or None. Raises nothing."""
    payload = json.dumps({"jsonrpc": "2.0", "method": "eth_chainId", "params": [], "id": 1}).encode()
    ctx = _ssl_context() if url.startswith("https://") else None
    for candidate in (url.rstrip("/") + "/", url.rstrip("/") + "/rpc", url):
        try:
            req = urllib.request.Request(
                candidate, data=payload,
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
                body = json.loads(resp.read())
            result = body.get("result") if isinstance(body, dict) else None
            if isinstance(result, str) and result.startswith("0x"):
                return result
        except Exception:
            continue
    return None


OCEAN_STATUS_KEYS = ("version", "nodeId", "id", "providerAddress", "software")


def ocean_bases(base: str = OCEAN_HEALTH_URL):
    """Split `OCEAN_HEALTH_URL` on commas (e.g. http://ocean:8000,http://127.0.0.1:8000)."""
    bases = [item.strip().rstrip("/") for item in (base or "").split(",") if item.strip()]
    return bases or ["http://127.0.0.1:8000"]


def ocean_health(base: str = OCEAN_HEALTH_URL) -> bool:
    """Real ocean-node health probe: `GET /` returns the node status JSON (v6.x)."""
    for item in ocean_bases(base):
        try:
            with urllib.request.urlopen(item + "/", timeout=TIMEOUT) as resp:
                if not (200 <= resp.status < 300):
                    continue
                body = json.loads(resp.read() or b"{}")
            if isinstance(body, dict) and any(key in body for key in OCEAN_STATUS_KEYS):
                return True
        except Exception:
            continue
    return False


def main() -> int:
    info = ip_info()
    udp_ok = stun_binding(STUN_SERVER, STUN_PORT)
    nats_ok = tcp_ping(NATS_HOST, NATS_PORT)
    rpc_ok = True
    rpc_detail = None
    if RPC_PROXY:
        rpc_detail = rpc_chain_id(RPC_PROXY)
        rpc_ok = rpc_detail is not None
    ocean_ok = ocean_health()
    result = {
        "ip": info,
        "udp_ok": udp_ok,
        "stun": f"{STUN_SERVER}:{STUN_PORT}",
        "nats_ok": nats_ok,
        "nats": f"{NATS_HOST}:{NATS_PORT}",
        "rpc_ok": rpc_ok,
        "rpc_chain_id": rpc_detail,
        "rpc_proxy": RPC_PROXY,
        "ocean_ok": ocean_ok,
        "ocean_health_url": OCEAN_HEALTH_URL,
        "ts": datetime.datetime.utcnow().isoformat() + "Z",
        "pass": bool(udp_ok and nats_ok and rpc_ok),
    }
    print(json.dumps(result))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
