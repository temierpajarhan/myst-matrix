# OmniDust_Convergence_V1

Multi-agent pipeline for consolidating crypto dust across chains into a single final address.

## Structure

- `config/pipeline_config.yaml` — global config (thresholds, economics, security).
- `prompts/` — system prompts for orchestrator and 4 workers.
- `schemas/mcp_tools.json` — MCP tool schemas (deterministic backend).
- `src/` — TypeScript backend service:
  - `security/signer.ts` — isolated enclave signer (keys never reach control plane).
  - `security/screening.ts` — token security screening (honeypot, tax, whitelist).
  - `tools/` — MCP tool implementations.
  - `workers/` — 4 worker implementations.
  - `orchestrator/` — tick cycle, dispatches workers in parallel.
  - `index.ts` — entry point.

## Security model

- LLM operates only in control plane: wallet_id, quotes, simulations.
- Private keys live only in the isolated signer (enclave/MPC/hardware).
- Every tx requires simulation + NetGain > min_net_profit_usd.
- Signer policy engine hardcodes destination_address — even prompt injection cannot redirect funds.
- EIP-7702 delegation is cleared to zero address after sweep.

## Run

```bash
npm run build:omnidust
npm run run:omnidust          # single tick, prints JSON plan
npm run daemon:omnidust       # continuous daemon, tick every 15 min
```

## Notes

- Blockchain RPC calls are stubbed; wire real providers in `tools/` and `workers/`.
- Destination address must be set in `config/pipeline_config.yaml` before production use.