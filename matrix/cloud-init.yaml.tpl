#cloud-config
# Oracle Always Free VM: multi-stream Layer 0 on tmpfs (RAM only, Zero-Local-Disk).
# myst needs NET_ADMIN (TUN); urnetwork and bitping work on outbound connections only.
package_update: true
packages:
  - docker.io
  - curl
  - iptables-persistent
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
runcmd:
  - systemctl enable --now docker
  # Shared RAM-backed root for all streams: myst state + urnetwork jwt + logs.
  - mkdir -p /run/myst-tmpfs/myst /run/myst-tmpfs/urnetwork /run/myst-tmpfs/bitping
  - mount -t tmpfs -o size=${tmpfs_size},mode=0700 tmpfs /run/myst-tmpfs || true
  - chmod 700 /run/myst-tmpfs /run/myst-tmpfs/urnetwork
  # Oracle Ubuntu images ship an INPUT REJECT rule; insert UDP node ports before it.
  - iptables -I INPUT 1 -p udp --dport 23000:23029 -j ACCEPT
  - iptables -I INPUT 1 -p tcp --dport 22 -j ACCEPT
  - netfilter-persistent save
  - docker pull ${image_url}
  - docker rm -f myst-mutator urnetwork bitpingd 2>/dev/null || true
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
