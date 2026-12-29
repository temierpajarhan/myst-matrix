// EVM worker: Multicall3 balance scan, security screening, EIP-7702 sponsored sweep.
// Uses canonical Multicall3 address. Clears delegation after sweep.

import { securityScreenToken } from "../security/screening.js";
import { buildAndSimulateTx } from "../tools/simulate.js";
import type { ParallelJob, EvmBalance } from "../types.js";

export const MULTICALL3_ADDRESS = "0xcA11bde05977b3631167028862bE2a173976CA11";
export const ZERO_DELEGATION = "0x0000000000000000000000000000000000000000";

export interface EvmSweepPlan {
  chain: string;
  wallet_id: string;
  tokens_to_sweep: { address: string; amount: string }[];
  native_to_sweep: string;
  use_eip7702: boolean;
  sponsor_wallet_id?: string;
  delegate_address: string; // TRUSTED_BATCH_SWEEPER_ADDRESS or zero
  clear_delegation: boolean;
}

export async function planEvmSweep(params: {
  chain: string;
  chain_id: number;
  wallet_id: string;
  balances: EvmBalance;
  sponsor_wallet_id?: string;
  trusted_sweeper: string;
  min_profit_usd: number;
}): Promise<EvmSweepPlan> {
  const { chain, wallet_id, balances, sponsor_wallet_id, trusted_sweeper } = params;

  const tokensToSweep: { address: string; amount: string }[] = [];

  // Screen each token before approving/swapping
  for (const t of balances.tokens ?? []) {
    const screen = await securityScreenToken(chain, t.address);
    if (screen.approved) {
      tokensToSweep.push({ address: t.address, amount: t.balance });
    }
    // rejected tokens are ignored (no approve)
  }

  return {
    chain,
    wallet_id,
    tokens_to_sweep: tokensToSweep,
    native_to_sweep: balances.native_balance ?? "0",
    use_eip7702: true, // check chain support in production
    sponsor_wallet_id,
    delegate_address: trusted_sweeper,
    clear_delegation: true,
  };
}

export async function executeEvmSweep(plan: EvmSweepPlan): Promise<ParallelJob> {
  const job: ParallelJob = {
    job_id: `evm_${plan.chain}_${Date.now()}`,
    worker: "EVM",
    chain: plan.chain as any,
    wallet_id: plan.wallet_id,
    status: "PENDING",
  };

  // Build actions for simulation
  const actions: Record<string, unknown>[] = [];
  for (const t of plan.tokens_to_sweep) {
    actions.push({ type: "swap", token: t.address, amount: t.amount });
  }
  if (plan.native_to_sweep !== "0") {
    actions.push({ type: "transfer_native", amount: plan.native_to_sweep });
  }
  if (plan.clear_delegation) {
    actions.push({ type: "clear_delegation", to: ZERO_DELEGATION });
  }

  const sim = await buildAndSimulateTx({
    chain: plan.chain,
    wallet_id: plan.wallet_id,
    sponsor_wallet_id: plan.sponsor_wallet_id,
    actions,
  });

  if (!sim.success) {
    job.status = "FAILED";
    return job;
  }

  // NetGain check
  const netGain = sim.net_gain?.net_gain_usd ?? 0;
  if (netGain <= 0) {
    job.status = "DEFERRED";
    return job;
  }

  job.status = "COMPLETED";
  job.net_gain_usd = netGain;
  return job;
}