# Akash SDL v2.0 template: mystnodes SDK client (no NET_ADMIN, no published ports).
# TequilAPI is not used by the SDK client and port 4050 is never exposed.
# Rendered by matrix/orchestrator.py; env values are double-quoted YAML scalars.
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
  placement:
    akash:
      pricing:
        myst-sdk-client:
          denom: uact
          amount: 500

deployment:
  myst-sdk-client:
    akash:
      profile: myst-sdk-client
      count: {{COUNT}}
