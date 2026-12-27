# Gemini Escalation Log

Automatically maintained by `matrix/gemini_advisor.py`.

## 2026-12-26T14:16:59.768647Z — SKIP

**Context:**
```
test error
```

**Response:**
GEMINI_API_KEY not set; skipping escalation

---

## 2026-12-26T16:xx — AI_STUDIO_AUDIT_RETRIEVED

**Context:**
```
Gemini audit retrieved from Google AI Studio chat (prompts/1C3tzMTgTGgnVWk4x97BqZzmQjbDOxOHG).
5 production blockers + 4 hidden mines identified:
1. Dockerfile (myst:1.43.8-alpine) vs deploy.sdl.tpl (mystnodes-sdk-client) mismatch.
2. Keystore transfer verified but not Registration + Beneficiary + Services + Firewall.
3. orchestrator.py tied to local docker exec; needs remote drivers.
4. myst.db corruption risk on hot backup / SIGTERM.
5. TLS trust (x509) for rpc-proxy; akt/tofu validation.
Hidden mines: random keystore password trap, SDK image registry publish, Oracle iptables REJECT rule, real JSON-RPC test.
```

**Response:**
Applied fixes:
- entrypoint.sh: passwords persisted to TMPFS_DIR/.{tequilapi,keystore}_pass (survive bundle migration); rpc-proxy CA cert installed to system trust store.
- Dockerfile / Dockerfile.sdk: added ca-certificates.
- cloud-init.yaml.tpl: UDP 23000:23029 inserted before OCI REJECT via iptables -I + netfilter-persistent save; ufw removed.
- probe.py + orchestrator.py: real JSON-RPC eth_chainId check against rpc-proxy.
- orchestrator.py: driver templates for docker/akash/oracle (PROBE_DRIVER env).
- gemini_advisor.py: reads GEMINI_API_KEY from file (GEMINI_KEY_FILE / matrix/.gemini_key).
Remaining: real Gemini call requires key file; beneficiary/service status needs live myst run.

---

## 2026-12-26T15:07:37.357786Z — ESCALATE

**Context:**
```
test error context
```

**Response:**
gemini call failed: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'API key not valid. Please pass a valid API key.', 'status': 'INVALID_ARGUMENT', 'details': [{'@type': 'type.googleapis.com/google.rpc.ErrorInfo', 'reason': 'API_KEY_INVALID', 'domain': 'googleapis.com', 'metadata': {'service': 'generativelanguage.googleapis.com'}}, {'@type': 'type.googleapis.com/google.rpc.LocalizedMessage', 'locale': 'en-US', 'message': 'API key not valid. Please pass a valid API key.'}]}}

---

## 2026-12-27T08:26:03.691096Z — SKIP

**Context:**
```
matrix validation smoke context: no API key present
```

**Response:**
GEMINI_API_KEY not set; skipping escalation

---
