#cloud-config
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
runcmd:
  - systemctl enable --now docker
  # Oracle Ubuntu images ship an INPUT REJECT rule; insert UDP node ports before it.
  - iptables -I INPUT 1 -p udp --dport 23000:23029 -j ACCEPT
  - iptables -I INPUT 1 -p tcp --dport 22 -j ACCEPT
  - netfilter-persistent save
  - docker pull ${image_url}
  - docker rm -f myst-mutator 2>/dev/null || true
  - >-
    docker run -d --name myst-mutator --restart unless-stopped
    --network host
    --cap-add NET_ADMIN --cap-add SETUID --cap-add SETGID
    --device /dev/net/tun
    --mount type=tmpfs,destination=/var/lib/mysterium-node,tmpfs-size=${tmpfs_size}
    --env-file /opt/myst.env
    ${image_url}
