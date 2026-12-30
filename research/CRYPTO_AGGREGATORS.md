# Crypto-native aggregator mutations (no Web2 auth)

Goal: seed and scale the MYST node distribution through channels that authenticate
with crypto keys instead of Web2 email/OAuth.

## Channels

### Code hosting / forges
| Channel | Auth | Local tool | Status | Next step |
|---|---|---|---|---|
| Radicle (radicle.xyz) | DID / SSH key | `rad` 1.11.0 installed | DONE: identity `z6MkqChzZQfko16u8UYgLzWaZkTnC4qARXPexHty9hpAAYik`, repo `rad:z2z7VFHuHjsN5fsW8mbhr5renyN8t` public, seeding scope=all, node running | push capsule updates, mirror to other seeds |
| Forgejo self-hosted | SSH keys (instance accounts) | docker available | BLOCKED (image not found on docker.io) | try codeberg registry or Forgejo package |
| Gitea self-hosted | SSH keys (instance accounts) | docker available; container running on 127.0.0.1:3300 (SSH 2222) | DONE | repo temir/myst-matrix pushed over SSH (id_rsa) |
| GitHub (existing remote) | SSH key (git@github.com) | git installed | remote configured | signed commit of capsule only |

### Artifact / content distribution
| Channel | Auth | Local tool | Status | Next step |
|---|---|---|---|---|
| IPFS | none (content addressing) | ipfs (kubo) installed + daemon running | DONE: CID `bafkreiazmbhgkakpilf3q7vja6kw3jwr2qwzeaifcqsa53gakvwtmfibhi` pinned, daemon LaunchAgent `com.temir.ipfs-daemon` | replicate to more peers, IPNS name |
| Arweave | Ed25519 (derived from STATE_KEY) | storage.py driver | DONE: upload accepted `arweave://RapZY6XVuYY1b5MoqCbSXrzoJlTUFDHOJ79GV3DFJRI` (gateway retrieval pending indexing) | retry GET later, verify |
| Nostr / Blossom | secp256k1 (BIP340) | @noble/curves present | DONE: published to nos.lol + relay.primal.net (pubkey 30c14c...454f, event 3c7b761a...) | publish to more relays, kind 30078 |
| ArDrive Turbo | wallet | via storage.py | free tier <= 100 KiB | upload small capsule |

### Compute / node replica slots
| Channel | Auth | Local tool | Status | Next step |
|---|---|---|---|---|
| Akash | wallet | env AKASH_* empty | not configured | set AKASH_API_KEY, deploy SDL |
| Golem | wallet | yapapi (project) | env TBD | run golem provider task |
| Phala | wallet | env TBD | not configured | TEE deploy |
| iroh | keypair | layer1 crates | present | P2P state transfer |

### Notebook / lab mutation
| Channel | Auth | Local tool | Status | Next step |
|---|---|---|---|---|
| Jupyter (local) | none | installed | available | notebook that bootstraps node from capsule |
| Google Colab | Google (Web2) | n/a | excluded | do not use (Web2 auth) |

## Non-secret node capsule
File: `seed/capsule.json`. Contains identity, version, beneficiary, services, endpoints.
Never includes keys, seeds, passwords, api keys.
