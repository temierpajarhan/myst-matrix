# NEXT (infinite goals queue)

- [x] A1 Radicle identity + init + publish (rid: rad:z2z7VFHuHjsN5fsW8mbhr5renyN8t)
- [x] A2 Gitea self-hosted (Docker Desktop 28.1.1, container gitea on 127.0.0.1:3300, SSH 2222, repo temir/myst-matrix pushed; Forgejo image still missing)
- [x] A3 IPFS pin capsule (CID bafkreiazmbhgkakpilf3q7vja6kw3jwr2qwzeaifcqsa53gakvwtmfibhi, daemon running)
- [x] A4 Arweave upload accepted (arweave://RapZY6XVuYY1b5MoqCbSXrzoJlTUFDHOJ79GV3DFJRI; retrieval via gateway pending indexing)
- [x] A5 Nostr publish OK on nos.lol + relay.primal.net (pubkey 30c14c92370ee295e3e38a96bc306cc143c26c73e8c9b99f6a2d5019486f454f, event 3c7b761a...)
- [x] A7 Jupyter bootstrap notebook (seed/myst-node-bootstrap.ipynb)
- [x] A8 GitHub signed commit of capsule (DONE: unencrypted ~/.ssh/id_rsa is registered on GitHub; git commit.gpgsign=true with user.signingkey=~/.ssh/id_rsa.pub)
- [ ] A6 Akash/Golem/Phala replica slots (BLOCKED: no mainnet AKT funds; created Akash key temir (akash16f7...) and sandbox testnet key temir2 with 25 test AKT; sandbox deploy failed due to denom mismatch; orchestrator dry-run ok; myst image pulled)
- [x] A9 Blossom: tried 6 servers; only blossom.primal.net accepted capsule (HTTP 200). Others returned 401/403/415 (auth/payment/file-type limits).
- [x] A10 Nostr: published to 9 relays (nos.lol, primal, snort, offchain, mom, nostr.net OK; damus 503; oxtr/info blocked). Event 3c77fab... found on nos.lol.
- [x] A11 IPNS: published name (12D3KooW... == k51...) -> CID; resolve OK (verified both forms).
- [x] A12 Radicle: node connected to 3 peers (js2.cloud, qmooku, openface); seeding policy scope=all for rid; inventory updated.
- [x] A13 Quota: extended free_quota_navigator with blossom + ipns pools (18 total); web search unavailable, no new external compute confirmed.
