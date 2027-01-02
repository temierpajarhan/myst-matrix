#cloud-config
# Oracle Always Free VM: multi-stream Layer 0 on tmpfs (RAM only, Zero-Local-Disk).
# myst needs NET_ADMIN (TUN); ocean-node and layer1-bridge work on outbound
# connections plus the public P2P ports 9000/9001 and HTTP API 8000.
package_update: true
packages:
  - docker.io
  - curl
  - iptables-persistent
  - dnsmasq
debconf_selections:
  iptables-persistent: iptables-persistent/autosave_v4 boolean true
  iptables-persistent: iptables-persistent/autosave_v6 boolean true
write_files:
  - path: /opt/myst.env
    permissions: '0600'
    owner: root:root
    content: |
      BENEFICIARY=${beneficiary}
      NODE_ID=${node_id}
      STATE_KEY=${state_key}
      STATE_URL=${state_url}
      STATE_PUSH_URL=${state_push_url}
      RPC_PROXY=${rpc_proxy}
      MMN_API_KEY=${mmn_api_key}
      ALLOW_FREE_REG_FALLBACK=${allow_free_reg_fallback}
      MESH_NAME=${mesh_name}
      BACKUP_INTERVAL=${backup_interval}
      RPC_PROXY_CA_CERT=${rpc_proxy_ca_cert}
      WEBDAV_USER=${webdav_user}
      WEBDAV_PASS=${webdav_pass}
      OCEAN_PRIVATE_KEY=${ocean_private_key}
      OCEAN_DB_DIR=/var/lib/mysterium-node/ocean-db
      OCEAN_HEALTH_URL=http://127.0.0.1:8000
      ALLOWED_ADMINS=${allowed_admins}
      RPCS=${rpcs}
      CAPSULE_BUS=${capsule_bus}
  # ocean-node: pure crypto-only stream next to myst (no NET_ADMIN, no Web2).
  - path: /opt/ocean.env
    permissions: '0600'
    owner: root:root
    content: |
      PRIVATE_KEY=${ocean_private_key}
      DB_TYPE=sqlite
      DB_PATH=/usr/src/app/databases
      ALLOWED_ADMINS=${allowed_admins}
      HTTP_API_PORT=8000
      P2P_ENABLE_IPV4=true
      P2P_ENABLE_IPV6=false
      P2P_ipV4BindTcpPort=9000
      P2P_ipV4BindWsPort=9001
      P2P_ANNOUNCE_ADDRESSES=${p2p_announce_addresses}
      RPCS=${rpcs}
      PAYMENT_NETWORK=base
      PAYMENT_WALLET=${beneficiary}
      NODE_ID=${node_id}
      CAPSULE_BUS=${capsule_bus}
  # URnetwork reads its JWT from /root/.urnetwork/jwt (mounted from the shared tmpfs).
  - path: /opt/urnetwork.env
    permissions: '0600'
    owner: root:root
    content: |
      UR_JWT_B64=${ur_jwt_b64}
      UR_AUTH_CODE=${ur_auth_code}
  - path: /opt/bitping.env
    permissions: '0600'
    owner: root:root
    content: |
      BITPING_EMAIL=${bitping_email}
      BITPING_PASSWORD=${bitping_password}
  # Lightweight local caching DNS resolver (127.0.0.1) for DNS tail acceleration.
  - path: /etc/dnsmasq.d/myst-cache.conf
    permissions: '0644'
    owner: root:root
    content: |
      listen-address=127.0.0.1
      bind-interfaces
      cache-size=1000
      no-resolv
      server=1.1.1.1
      server=8.8.8.8
runcmd:
  # Kernel/network tuning for WireGuard + QUIC and Quality Oracle UDP buffers.
  - sysctl -w net.core.rmem_max=26214400
  - sysctl -w net.core.wmem_max=26214400
  - sysctl -w net.core.default_qdisc=fq
  - modprobe tcp_bbr || true
  - sysctl -w net.ipv4.tcp_congestion_control=bbr
  - systemctl enable --now docker
  - systemctl enable --now dnsmasq || true
  # Shared RAM-backed root for all streams: myst state + ocean db + urnetwork jwt + logs.
  - mkdir -p /run/myst-tmpfs/myst /run/myst-tmpfs/ocean-db /run/myst-tmpfs/urnetwork /run/myst-tmpfs/bitping
  - mount -t tmpfs -o size=${tmpfs_size},mode=0700,exec tmpfs /run/myst-tmpfs || true
  - chmod 700 /run/myst-tmpfs /run/myst-tmpfs/urnetwork
  # ocean-node runs as unprivileged user node (uid 1000); databases dir is 1777.
  - chmod 1777 /run/myst-tmpfs/ocean-db
  # Oracle Ubuntu images ship an INPUT REJECT rule; insert node ports before it.
  - iptables -I INPUT 1 -p udp --dport 23000:23029 -j ACCEPT
  - iptables -I INPUT 1 -p tcp --dport 9000:9001 -j ACCEPT
  - iptables -I INPUT 1 -p tcp --dport 8000 -j ACCEPT
  - iptables -I INPUT 1 -p tcp --dport 22 -j ACCEPT
  - netfilter-persistent save
  - docker pull ${image_url}
  - docker pull ${ocean_image}
  - docker rm -f myst-mutator ocean-node urnetwork bitpingd 2>/dev/null || true
  # Non-interactive URnetwork auth: inject a ready JWT into the shared tmpfs.
  - >-
    if [ -n "${ur_jwt_b64}" ]; then
    printf '%s' "${ur_jwt_b64}" | base64 -d > /run/myst-tmpfs/urnetwork/jwt;
    chmod 600 /run/myst-tmpfs/urnetwork/jwt; fi
  - >-
    docker run -d --name myst-mutator --restart unless-stopped
    --network host
    --cap-add NET_ADMIN --cap-add SETUID --cap-add SETGID
    --device /dev/net/tun
    --mount type=bind,source=/run/myst-tmpfs/myst,destination=/var/lib/mysterium-node
    --mount type=bind,source=/run/myst-tmpfs/urnetwork,destination=/var/lib/mysterium-node/urnetwork
    --env-file /opt/myst.env
    ${image_url}
  - >-
    docker run -d --name ocean-node --restart unless-stopped
    --network host
    --user node --entrypoint /usr/bin/dumb-init
    --cap-drop ALL --security-opt no-new-privileges
    --env-file /opt/ocean.env
    --mount type=bind,source=/run/myst-tmpfs/ocean-db,destination=/usr/src/app/databases
    ${ocean_image}
    node --import ./dist/telemetry/otel.js --max-old-space-size=28784 --trace-warnings --experimental-specifier-resolution=node dist/index.js
  - >-
    docker run -d --name urnetwork --restart unless-stopped
    --network host
    --cap-drop ALL --security-opt no-new-privileges
    --env-file /opt/urnetwork.env
    --mount type=bind,source=/run/myst-tmpfs/urnetwork,destination=/root/.urnetwork
    ${ur_image}
  - >-
    docker run -d --name bitpingd --restart unless-stopped
    --network host
    --cap-drop ALL --security-opt no-new-privileges
    --env-file /opt/bitping.env
    --mount type=bind,source=/run/myst-tmpfs/bitping,destination=/root/.bitping
    ${bitping_image}
