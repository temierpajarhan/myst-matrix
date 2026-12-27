# Akash SDL v2.0 template: multi-stream Layer 0 (myst SDK client + URnetwork + Bitping).
# No NET_ADMIN and no published ports: every stream works on outbound connections only.
# Rendered by matrix/orchestrator.py (render_sdl / _render_sdl); env values are
# double-quoted YAML scalars. Optional streams are injected as whole YAML blocks,
# so the rendered file is the only artifact that `akt sdl validate` must accept.
version: "2.0"

services:
  myst-sdk-client:
    image: "{{SDK_IMAGE}}"
    env:
      - "MYST_SDK_TOKEN={{MYST_SDK_TOKEN}}"
      - "BENEFICIARY={{BENEFICIARY}}"
      - "STATE_KEY={{STATE_KEY}}"
      - "STATE_URL={{STATE_URL}}"
      - "STATE_PUSH_URL={{STATE_PUSH_URL}}"
      - "RPC_PROXY={{RPC_PROXY}}"
      - "RPC_PROXY_CA_CERT={{RPC_PROXY_CA_CERT}}"
      - "MESH_NAME={{MESH_NAME}}"
      - "BACKUP_INTERVAL={{BACKUP_INTERVAL}}"
    expose:
      - port: 51820
        as: 51820
        proto: udp
        to:
          - global: true
    resources:
      cpu:
        units: 0.5
      memory:
        size: 512Mi
      storage:
        size: 1Gi
{{URNETWORK_SERVICE}}
{{BITPING_SERVICE}}

profiles:
  compute:
    myst-sdk-client:
      resources:
        cpu:
          units: 0.5
        memory:
          size: 512Mi
        storage:
          size: 1Gi
{{URNETWORK_PROFILE}}
{{BITPING_PROFILE}}
  placement:
    akash:
      pricing:
        myst-sdk-client:
          denom: uact
          amount: 500
{{URNETWORK_PRICING}}
{{BITPING_PRICING}}

deployment:
  myst-sdk-client:
    akash:
      profile: myst-sdk-client
      count: {{COUNT}}
{{URNETWORK_DEPLOYMENT}}
{{BITPING_DEPLOYMENT}}
