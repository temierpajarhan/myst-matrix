// Sui and Aptos workers: merge coins, reclaim storage rebates, consolidate balances.

import { buildAndSimulateTx } from "../tools/simulate.js";
import type { ParallelJob } from "../types.js";

export async function planSuiSweep(params: {
  wallet_id: string;
  destination: string;
}): Promise<{ wallet_id: string; actions: Record<string, unknown>[] }> {
  // MergeCoins + delete empty objects for storage rebate
  const actions: Record<string, unknown>[] = [
    { type: "merge_coins" },
    { type: "delete_empty_objects" },
    { type: "reclaim_storage_rebate" },
  ];
  return { wallet_id: params.wallet_id, actions };
}

export async function planAptosSweep(params: {
  wallet_id: string;
  destination: string;
}): Promise<{ wallet_id: string; actions: Record<string, unknown>[] }> {
  const actions: Record<string, unknown>[] = [{ type: "consolidate_coins" }];
  return { wallet_id: params.wallet_id, actions };
}

export async function executeObjectRentJob(
  chain: "sui" | "aptos",
  walletId: string,
  actions: Record<string, unknown>[]
): Promise<ParallelJob> {
  const job: ParallelJob = {
    job_id: `${chain}_${Date.now()}`,
    worker: "OBJECT_RENT",
    chain: chain as any,
    wallet_id: walletId,
    status: "PENDING",
  };

  const sim = await buildAndSimulateTx({ chain, wallet_id: walletId, actions });
  if (!sim.success) {
    job.status = "FAILED";
    return job;
  }
  const netGain = sim.net_gain?.net_gain_usd ?? 0;
  if (netGain <= 0) {
    job.status = "DEFERRED";
    return job;
  }
  job.status = "COMPLETED";
  job.net_gain_usd = netGain;
  return job;
}