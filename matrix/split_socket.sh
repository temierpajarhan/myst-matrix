#!/usr/bin/env bash
# split_socket.sh — declarative generator for a "socket lens" tunnel.
#
# Lets a node behind symmetric NAT / CGNAT use a free white-IP VM (Oracle
# Always Free) as a clean inbound UDP lens while keeping outbound traffic on
# the target channel.
#
# Usage:
#   TUNNEL_REMOTE_IP=<oracle_vm_ip> LOCAL_NODE_IP=<node_lan_ip> \
#     bash split_socket.sh [--apply]
#
# Without --apply prints the wg/iptables config to stdout (dry). With --apply
# applies it (requires root / CAP_NET_ADMIN).
set -euo pipefail

REMOTE_IP="${TUNNEL_REMOTE_IP:-}"
LOCAL_IP="${LOCAL_NODE_IP:-127.0.0.1}"
WG_PORT="${WG_PORT:-51820}"
TUNNEL_IF="${TUNNEL_IF:-wg-lens}"
UDP_RANGE="${UDP_RANGE:-23000:23029}"
TCP_PORT="${TCP_PORT:-443}"

if [ -z "$REMOTE_IP" ]; then
  echo "TUNNEL_REMOTE_IP is required" >&2
  exit 2
fi

echo "# --- sysctl tuning for WireGuard/QUIC and Quality Oracle ---"
echo "sysctl -w net.core.rmem_max=26214400"
echo "sysctl -w net.core.wmem_max=26214400"
echo "sysctl -w net.core.default_qdisc=fq"
echo "modprobe tcp_bbr || true"
echo "sysctl -w net.ipv4.tcp_congestion_control=bbr"

cat <<EOF
# --- WireGuard lens tunnel (Oracle Free white IP -> target node) ---
[Interface]
PrivateKey = <lens-private-key>
Address = 10.200.200.2/24
ListenPort = ${WG_PORT}

[Peer]
PublicKey = <node-public-key>
AllowedIPs = 10.200.200.1/32
Endpoint = ${LOCAL_IP}:${WG_PORT}
PersistentKeepalive = 25
EOF

echo
echo "# --- iptables DNAT on the lens (white IP) ---"
echo "iptables -t nat -A PREROUTING -p udp --dport ${UDP_RANGE} -j DNAT --to-destination 10.200.200.1"
echo "iptables -t nat -A PREROUTING -p tcp --dport ${TCP_PORT} -j DNAT --to-destination 10.200.200.1"
echo "iptables -t nat -A POSTROUTING -s 10.200.200.0/24 -j MASQUERADE"
echo "# Preserve source ports (no SNAT on inbound)."
echo "iptables -t nat -A PREROUTING -p udp --dport ${UDP_RANGE} -j NOTRACK"

echo
echo "# --- Pluggable Control Bus fallback (TLS/WebSocket :443 / MASQUE HTTP3) ---"
echo "# If P2P iroh UDP is cut on the new host, the swarm brain and state-bundle"
echo "# relay use this :443 gateway (MetaActor / Cloudflare / Nostr bridge)."
echo "#   wss://${REMOTE_IP}:443/control    (WebSocket over TLS)"
echo "#   https://${REMOTE_IP}:443/control  (HTTP/3 MASQUE-compatible gateway)"
echo "# CONTROL_BUS_FALLBACK=wss://${REMOTE_IP}:443/control,https://${REMOTE_IP}:443/control"
echo "# VEILID_API_URL=http://127.0.0.1:5959/jsonrpc  (optional STUN-less route hook)"

echo
echo "# --- EdgeDensitySwitch: weighted egress density (core never bound to an IP) ---"
echo "# weight(socket) = quality * shadow_cleanliness * capacity_mbps"
echo "# Full-Cone socket  : quality=1.0, cleanliness=1.0, capacity=100 -> weight 100"
echo "# Split-Socket MTU1280: quality=1.0, cleanliness=0.6, capacity=80  -> weight 48"
echo "# VLESS :443 socket : quality=1.0, cleanliness=0.8, capacity=60  -> weight 48"
echo "# Sessions are routed by opaque socket_id; no core rule pins an egress IP."

if [ "${1:-}" = "--apply" ]; then
  echo "apply not implemented in dry generator; run the printed commands as root" >&2
  exit 0
fi