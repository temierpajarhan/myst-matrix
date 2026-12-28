# Akash SDL v2.0 template: pure crypto-only profile (no Web2 API tokens).
#   ocean  = oceanprotocol/ocean-node (P2P 9000/9001, HTTP API 8000, SQLite in tmpfs)
#   layer1 = layer1-bridge + cfc_granule.wasm from the `layer1-latest` release
#            (iroh-gossip + ChiralCommutator + cfc_state.bin in tmpfs)
# Rendered by matrix/orchestrator.py (render_sdl / _render_sdl); env values are
# double-quoted YAML scalars. The rendered file is the only artifact that
# `akt sdl validate` must accept (0 errors / 0 warnings).
version: "2.0"

services:
  ocean:
    image: "{{OCEAN_IMAGE}}"
    env:
      - "PRIVATE_KEY={{OCEAN_PRIVATE_KEY}}"
      - "DB_TYPE=sqlite"
      - "DB_PATH=/usr/src/app/databases"
      - "ALLOWED_ADMINS={{ALLOWED_ADMINS}}"
      - "HTTP_API_PORT=8000"
      - "P2P_ENABLE_IPV4=true"
      - "P2P_ENABLE_IPV6=false"
      - "P2P_ipV4BindTcpPort=9000"
      - "P2P_ipV4BindWsPort=9001"
      - "P2P_ANNOUNCE_ADDRESSES={{P2P_ANNOUNCE_ADDRESSES}}"
      - "RPCS={{RPCS}}"
      - "PAYMENT_NETWORK=base"
      - "PAYMENT_WALLET={{BENEFICIARY}}"
      - "NODE_ID={{NODE_ID}}"
      - "CAPSULE_BUS={{CAPSULE_BUS}}"
    command:
      - "/usr/bin/dumb-init"
    args:
      - "node"
      - "--import"
      - "./dist/telemetry/otel.js"
      - "--max-old-space-size=28784"
      - "--trace-warnings"
      - "--experimental-specifier-resolution=node"
      - "dist/index.js"
    expose:
      - port: 8000
        as: 8000
        proto: tcp
        to:
          - global: true
      - port: 9000
        as: 9000
        proto: tcp
        to:
          - global: true
      - port: 9001
        as: 9001
        proto: tcp
        to:
          - global: true
    resources:
      cpu:
        units: 2.0
      memory:
        size: 2Gi
      storage:
        size: 2Gi
  layer1:
    image: "{{LAYER1_IMAGE}}"
    env:
      - "NODE_ID={{NODE_ID}}"
      - "OCEAN_HEALTH_URL=http://ocean:8000,http://127.0.0.1:8000"
      - "CAPSULE_BUS={{CAPSULE_BUS}}"
      - "LAYER1_RELEASE_URL={{LAYER1_RELEASE_URL}}"
    command:
      - "/bin/sh"
      - "-c"
    args:
      - >-
        set -u;
        mkdir -p /tmp/layer1;
        if [ ! -x /tmp/layer1/layer1-bridge ]; then
          curl -fsSL "$LAYER1_RELEASE_URL" -o /tmp/layer1/release.tar.gz
          && tar -C /tmp/layer1 -xzf /tmp/layer1/release.tar.gz
          && chmod +x /tmp/layer1/layer1-bridge
          || echo "layer1 release download failed" >&2;
        fi;
        if [ -x /tmp/layer1/layer1-bridge ] && [ -s /tmp/layer1/cfc_granule.wasm ] && [ ! -s /tmp/layer1/cfc_granule.cwasm ]; then
          /tmp/layer1/layer1-bridge --op granule-cwasm --file /tmp/layer1/cfc_granule.wasm --out /tmp/layer1/cfc_granule.cwasm || true;
        fi;
        while true; do
          if [ -x /tmp/layer1/layer1-bridge ] && [ -s /tmp/layer1/cfc_granule.cwasm ]; then
            OCEAN=0; for U in $(echo "$OCEAN_HEALTH_URL" | tr ',' ' '); do if curl -sf --max-time 4 "$U/" 2>/dev/null | grep -q '"version"'; then OCEAN=1; break; fi; done;
            /tmp/layer1/layer1-bridge --op swarm-tick --node-id "$NODE_ID" --input "{\"myst_quality\":1,\"myst_nat\":1,\"ocean_alive\":$OCEAN,\"rpc_rtt_ms\":120,\"loss_pct\":1,\"ttl_left_s\":3600}" --state-file /tmp/layer1/cfc_state.bin --cwasm /tmp/layer1/cfc_granule.cwasm --wasm /tmp/layer1/cfc_granule.wasm >> /tmp/layer1/tick.jsonl 2>&1 || true;
          fi;
          sleep 30;
        done
    resources:
      cpu:
        units: 0.5
      memory:
        size: 512Mi
      storage:
        size: 512Mi

profiles:
  compute:
    ocean:
      resources:
        cpu:
          units: 2.0
        memory:
          size: 2Gi
        storage:
          size: 2Gi
    layer1:
      resources:
        cpu:
          units: 0.5
        memory:
          size: 512Mi
        storage:
          size: 512Mi
  placement:
    akash:
      pricing:
        ocean:
          denom: uact
          amount: 1000
        layer1:
          denom: uact
          amount: 250

deployment:
  ocean:
    akash:
      profile: ocean
      count: {{COUNT}}
  layer1:
    akash:
      profile: layer1
      count: {{COUNT}}
