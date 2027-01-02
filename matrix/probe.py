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
import time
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


def _parse_xor_mapped(data: bytes, txid: bytes) -> tuple:
    """Parse XOR-MAPPED-ADDRESS from a STUN binding response.

    Returns (ip_str, port_int) or (None, None).
    """
    if len(data) < 20:
        return None, None
    magic = 0x2112A442
    try:
        msg_type, length, cookie, rx_txid = struct.unpack("!HHI12s", data[:20])
    except struct.error:
        return None, None
    if msg_type != 0x0101 or cookie != magic or rx_txid != txid:
        return None, None
    offset = 20
    end = 20 + length
    while offset + 4 <= end and offset + 4 <= len(data):
        attr_type, attr_len = struct.unpack("!HH", data[offset:offset + 4])
        value_start = offset + 4
        value_end = value_start + attr_len
        if attr_type == 0x0020 and attr_len >= 8:  # XOR-MAPPED-ADDRESS
            # RFC 5389: reserved byte then family byte.
            family = data[value_start + 1] if value_start + 1 < len(data) else 0
            if family == 0x01:  # IPv4
                xport = struct.unpack("!H", data[value_start + 2:value_start + 4])[0]
                port = xport ^ (magic >> 16)
                xaddr = struct.unpack("!I", data[value_start + 4:value_start + 8])[0]
                addr = xaddr ^ magic
                ip = socket.inet_ntoa(struct.pack("!I", addr))
                return ip, port
        # attributes are padded to 4-byte boundary
        offset = value_start + attr_len
        if attr_len % 4:
            offset += 4 - (attr_len % 4)
    return None, None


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


def stun_nat_type(server1: str = "stun.l.google.com", port1: int = 19302,
                  server2: str = "stun1.l.google.com", port2: int = 19302,
                  timeout: float = TIMEOUT) -> dict:
    """Two-server STUN NAT classifier (RFC 5389).

    Uses ONE bound local UDP socket to two different STUN servers/ports and
    compares the XOR-MAPPED-ADDRESS (external IP + port) returned by each.

    Returns dict with keys: nat_type (full_cone|symmetric|blocked),
    public_ip, mapped_port_1, mapped_port_2.
    """
    result = {"nat_type": "blocked", "public_ip": None,
              "mapped_port_1": None, "mapped_port_2": None}
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("", 0))
        sock.settimeout(timeout)
        txid1 = os.urandom(12)
        txid2 = os.urandom(12)
        msg1 = struct.pack("!HHI", 0x0001, 0x0000, 0x2112A442) + txid1
        msg2 = struct.pack("!HHI", 0x0001, 0x0000, 0x2112A442) + txid2
        sock.sendto(msg1, (server1, port1))
        sock.sendto(msg2, (server2, port2))
        # Collect up to two responses.
        responses = {}
        deadline = time.time() + timeout if False else None
        import time as _t
        end = _t.time() + timeout
        while _t.time() < end and len(responses) < 2:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                break
            # Match by txid.
            if len(data) >= 20:
                _, _, _, rx_txid = struct.unpack("!HHI12s", data[:20])
                if rx_txid == txid1:
                    responses[1] = (data, txid1)
                elif rx_txid == txid2:
                    responses[2] = (data, txid2)
        # Parse.
        ip1, port1m = (None, None)
        ip2, port2m = (None, None)
        if 1 in responses:
            ip1, port1m = _parse_xor_mapped(responses[1][0], responses[1][1])
        if 2 in responses:
            ip2, port2m = _parse_xor_mapped(responses[2][0], responses[2][1])
        result["mapped_port_1"] = port1m
        result["mapped_port_2"] = port2m
        if ip1 is None and ip2 is None:
            result["nat_type"] = "blocked"
            return result
        # Pick whichever IP we got.
        public_ip = ip1 if ip1 is not None else ip2
        result["public_ip"] = public_ip
        if port1m is not None and port2m is not None:
            if port1m == port2m:
                result["nat_type"] = "full_cone"
            else:
                result["nat_type"] = "symmetric"
        elif port1m is not None or port2m is not None:
            # Only one response: treat as blocked-ish (conservative).
            result["nat_type"] = "blocked"
        return result
    except Exception:
        result["nat_type"] = "blocked"
        return result
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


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


def has_kvm() -> bool:
    """True when /dev/kvm exists and is usable (Golem VM runtime)."""
    import os as _os
    path = _os.environ.get("KVM_DEVICE", "/dev/kvm")
    try:
        return _os.path.exists(path) and _os.access(path, _os.R_OK | _os.W_OK)
    except Exception:
        return False


def ipv6_direct(host: str = "2606:4700:4700::1111", port: int = 443,
                timeout: float = TIMEOUT) -> bool:
    """Direct IPv6 reachability check (no STUN)."""
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((host, port))
        sock.close()
        return True
    except Exception:
        return False


def ws_http3_443(host: str = "cloudflare-quic.com", port: int = 443,
                 timeout: float = TIMEOUT) -> bool:
    """WebSocket/HTTP3 :443 reachability (control-bus fallback transport)."""
    return tcp_ping(host, port, timeout)


def address_matrix(ipv4_host: str = "stun.l.google.com", ipv4_port: int = 19302,
                   tcp_host: str = "1.1.1.1", tcp_port: int = 443,
                   v6_host: str = "2606:4700:4700::1111", ws_host: str = "cloudflare-quic.com",
                   timeout: float = TIMEOUT) -> dict:
    """AutoNAT v2 style per-address / per-protocol availability matrix.

    One closed UDP path never kills the node: ipv4_tcp443, ipv6_direct and
    ws_http3_443 are probed independently and can carry the control bus.
    """
    ipv4_udp = bool(stun_binding(ipv4_host, ipv4_port, timeout))
    ipv4_tcp443 = bool(tcp_ping(tcp_host, tcp_port, timeout))
    v6 = bool(ipv6_direct(v6_host, 443, timeout))
    ws = bool(ws_http3_443(ws_host, 443, timeout))
    kvm = has_kvm()
    return {
        "ipv4_udp": ipv4_udp,
        "ipv4_tcp443": ipv4_tcp443,
        "ipv6_direct": v6,
        "ws_http3_443": ws,
        "has_kvm": kvm,
        "has_any_control_path": bool(ipv4_udp or ipv4_tcp443 or v6 or ws),
        "preferred_control": ("iroh-udp" if ipv4_udp else
                              "masque-ws-443" if (ws or ipv4_tcp443) else
                              "ipv6-direct" if v6 else "none"),
    }


def host_resources() -> dict:
    """Real host resources: cpu_cores, ram_mb, has_net_admin, ip_type, public_ip."""
    import os as _os
    cpu_cores = _os.cpu_count() or 1
    # RAM from /proc/meminfo
    ram_mb = 0
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    kb = int(parts[1])
                    ram_mb = kb // 1024
                    break
    except Exception:
        ram_mb = 0
    # has_net_admin: check CAP_NET_ADMIN in CapEff (bit 12).
    has_net_admin = False
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("CapEff:"):
                    cap = int(line.split()[1], 16)
                    has_net_admin = bool(cap & (1 << 12))
                    break
    except Exception:
        has_net_admin = (_os.geteuid() == 0)
    # ip_type via ip_info hosting flag (best-effort, real lookup).
    info = ip_info()
    hosting = info.get("hosting")
    if hosting is True:
        ip_type = "hosting"
    elif hosting is False:
        ip_type = "residential"
    else:
        ip_type = "unknown"
    return {
        "cpu_cores": cpu_cores,
        "ram_mb": ram_mb,
        "has_net_admin": has_net_admin,
        "ip_type": ip_type,
        "public_ip": info.get("ip"),
        "isp": info.get("isp"),
        "org": info.get("org"),
        "has_kvm": has_kvm(),
        "has_dev_kvm": has_kvm(),
    }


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
    nat = stun_nat_type()
    udp_ok = stun_binding(STUN_SERVER, STUN_PORT)
    nats_ok = tcp_ping(NATS_HOST, NATS_PORT)
    rpc_ok = True
    rpc_detail = None
    if RPC_PROXY:
        rpc_detail = rpc_chain_id(RPC_PROXY)
        rpc_ok = rpc_detail is not None
    ocean_ok = ocean_health()
    resources = host_resources()
    matrix = address_matrix()
    result = {
        "address_matrix": matrix,
        "has_kvm": matrix["has_kvm"],
        "ip": info,
        "nat": nat,
        "nat_type": nat.get("nat_type"),
        "public_ip": nat.get("public_ip") or info.get("ip"),
        "host_resources": resources,
        "cpu_cores": resources["cpu_cores"],
        "ram_mb": resources["ram_mb"],
        "has_net_admin": resources["has_net_admin"],
        "ip_type": resources["ip_type"],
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
        # AutoNAT v2: one closed UDP path never kills the node.
        "pass": bool(matrix["has_any_control_path"] and nats_ok and rpc_ok),
    }
    print(json.dumps(result))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())


# --- DNS tail monitoring + UDP buffer / IPv6 diagnostics (Traffic Mutations) ---

def dns_resolve_time(host, timeout=TIMEOUT):
    """Measure actual DNS resolution time (ms) for a host. Returns None on failure."""
    import time as _t
    started = _t.monotonic()
    try:
        socket.getaddrinfo(host, None)
        return round((_t.monotonic() - started) * 1000.0, 3)
    except Exception:
        return None


def dns_resolve_times(hosts=None, timeout: float = TIMEOUT) -> dict:
    if hosts is None:
        hosts = ["observer.mysterium.network", "broker.mysterium.network",
                 "polygon-bor-rpc.publicnode.com", "1.1.1.1"]
    return {h: dns_resolve_time(h, timeout) for h in hosts}


measure_dns = dns_resolve_times
dns_resolve = dns_resolve_time
dns_tail = dns_resolve_times


def udp_buffer_diag() -> dict:
    """Diagnose kernel UDP buffer settings without changing system config."""
    out = {"rmem_max": None, "wmem_max": None, "rmem_default": None,
           "wmem_default": None, "udp_mem": None, "ok": False}
    paths = {
        "rmem_max": "/proc/sys/net/core/rmem_max",
        "wmem_max": "/proc/sys/net/core/wmem_max",
        "rmem_default": "/proc/sys/net/core/rmem_default",
        "wmem_default": "/proc/sys/net/core/wmem_default",
        "udp_mem": "/proc/sys/net/ipv4/udp_mem",
    }
    try:
        for key, path_ in paths.items():
            try:
                with open(path_) as fh:
                    out[key] = fh.read().strip()
            except Exception:
                pass
        # ok when buffers are reasonably large (>= 4 MiB) or non-Linux (None tolerated)
        rmem = out["rmem_max"]
        out["ok"] = (rmem is None) or (str(rmem).isdigit() and int(rmem) >= 4 * 1024 * 1024)
    except Exception:
        pass
    return out


def ipv6_channel(timeout: float = TIMEOUT) -> bool:
    """Alias for IPv6 reachability on the channel."""
    return bool(ipv6_direct(timeout=timeout))


has_ipv6 = ipv6_channel
ipv6_available = ipv6_channel


def local_dns_cache_config() -> str:
    """dnsmasq snippet for a lightweight local caching resolver (127.0.0.1)."""
    return ("listen-address=127.0.0.1\n"
            "bind-interfaces\n"
            "cache-size=1000\n"
            "no-resolv\n"
            "server=1.1.1.1\n"
            "server=8.8.8.8\n")
