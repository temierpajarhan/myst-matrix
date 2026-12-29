// Cross-chain router worker: threshold batching, quote selection, fee validation.
// Bridges only when pool >= threshold.

import { getQuotesAndFees } from "../tools/quotes.js";
import { buildAndSimulateTx } from "../tools/simulate.js";
import type { ParallelJob } from "../types.js";

export interface CrossChainBridgePlan {
  from_chain: string;
  to_chain: string;
  input_value_usd: number;
  pool_balance_usd: number;
  threshold_usd: number;
  should_bridge: boolean;
  reason?: string;
  best_quote?: {
    provider: string;
    expected_output_usd: number;
    fee_percent: number;
  };
}

export async function planCrossChainBridge(params: {
  from_chain: string;
  to_chain: string;
  from_asset: string;
  to_asset: string;
  pool_balance_usd: number;
  threshold_usd: number;
  max_bridge_fee_percent: number;
  amount_atomic: string;
}): Promise<CrossChainBridgePlan> {
  const {
    from_chain,
    to_chain,
    from_asset,
    to_asset,
    pool_balance_usd,
    threshold_usd,
    max_bridge_fee_percent,
    amount_atomic,
  } = params;

  const plan: CrossChainBridgePlan = {
    from_chain,
    to_chain,
    input_value_usd: pool_balance_usd,
    pool_balance_usd,
    threshold_usd,
    should_bridge: false,
  };

  // Threshold check
  if (pool_balance_usd < threshold_usd) {
    plan.reason = "BELOW_THRESHOLD_ACCUMULATE";
    return plan;
  }

  // Get quotes
  const { quotes } = await getQuotesAndFees({
    from_chain,
    to_chain,
    from_asset,
    to_asset,
    amount_atomic,
  });

  if (quotes.length === 0) {
    plan.reason = "NO_QUOTES";
    return plan;
  }

  // Pick best (max expected output)
  const best = quotes.reduce((a, b) =>
    Number(b.expected_output) > Number(a.expected_output) ? b : a
  );

  const expectedOutputUsd = Number(best.expected_output);
  const inputValueUsd = Number(amount_atomic) || pool_balance_usd;
  const ratio = inputValueUsd > 0 ? expectedOutputUsd / inputValueUsd : 0;

  // Fee validation: (ExpectedOutputUSD / InputValueUSD) >= (1 - max_bridge_fee_percent/100)
  if (ratio < 1 - max_bridge_fee_percent / 100) {
    plan.reason = "FEE_TOO_HIGH_DEFER";
    return plan;
  }

  plan.should_bridge = true;
  plan.best_quote = {
    provider: best.provider,
    expected_output_usd: expectedOutputUsd,
    fee_percent: best.fee_percent,
  };

  return plan;
}

export async function executeCrossChainBridge(
  plan: CrossChainBridgePlan
): Promise<ParallelJob> {
  const job: ParallelJob = {
    job_id: `crosschain_${plan.from_chain}_${Date.now()}`,
    worker: "CROSSCHAIN",
    chain: plan.from_chain as any,
    wallet_id: "aggregator",
    status: "PENDING",
  };

  if (!plan.should_bridge) {
    job.status = "DEFERRED";
    return job;
  }

  const actions = [
    {
      type: "bridge",
      from_chain: plan.from_chain,
      to_chain: plan.to_chain,
      provider: plan.best_quote?.provider,
      expected_output: plan.best_quote?.expected_output_usd,
    },
  ];

  const sim = await buildAndSimulateTx({
    chain: plan.from_chain,
    wallet_id: "aggregator",
    actions,
  });

  if (!sim.success) {
    job.status = "FAILED";
    return job;
  }

  job.status = "COMPLETED";
  job.net_gain_usd = plan.best_quote?.expected_output_usd;
  return job;
}