// UTXO worker: discovers UTXOs across derivations, filters by fee profitability,
// builds many-to-one batch tx. BTC uses Taproot priority. Defers when fee rate too high.

import { buildAndSimulateTx } from "../tools/simulate.js";
import { getQuotesAndFees } from "../tools/quotes.js";
import type { ParallelJob, Utxo } from "../types.js";

export interface UtxoSweepPlan {
  chain: string;
  wallet_id: string;
  inputs: Utxo[];
  fee_rate: number;
  deferred: boolean;
  reason?: string;
  destination: string;
}

export function filterProfitableUtxos(
  utxos: Utxo[],
  feeRateSatVb: number,
  bytesPerInput: number
): Utxo[] {
  return utxos.filter((u) => {
    const inputCostSat = bytesPerInput * feeRateSatVb;
    return u.value_sat > inputCostSat;
  });
}

export async function planUtxoSweep(params: {
  chain: string;
  wallet_id: string;
  utxos: Utxo[];
  btc_max_fee_sat_vb: number;
  destination: string;
}): Promise<UtxoSweepPlan> {
  const { chain, wallet_id, utxos, btc_max_fee_sat_vb, destination } = params;

  const { fee_rate } = await getQuotesAndFees({
    from_chain: chain,
    to_chain: chain,
    from_asset: "NATIVE",
    to_asset: "NATIVE",
    amount_atomic: "0",
  });

  const feeRate = Number(fee_rate);

  // BTC fee gate
  if (chain === "bitcoin" && feeRate > btc_max_fee_sat_vb) {
    return {
      chain,
      wallet_id,
      inputs: [],
      fee_rate: feeRate,
      deferred: true,
      reason: "DEFERRED_WAIT_LOW_FEE",
      destination,
    };
  }

  const profitable = filterProfitableUtxos(utxos, feeRate, 68); // ~68 bytes per P2WPKH input

  // Batch limit: 150-200 inputs
  const batched = profitable.slice(0, 180);

  return {
    chain,
    wallet_id,
    inputs: batched,
    fee_rate: feeRate,
    deferred: false,
    destination,
  };
}

export async function executeUtxoSweep(plan: UtxoSweepPlan): Promise<ParallelJob> {
  const job: ParallelJob = {
    job_id: `utxo_${plan.chain}_${Date.now()}`,
    worker: "UTXO",
    chain: plan.chain as any,
    wallet_id: plan.wallet_id,
    status: "PENDING",
  };

  if (plan.deferred) {
    job.status = "DEFERRED";
    return job;
  }

  if (plan.inputs.length === 0) {
    job.status = "COMPLETED";
    job.net_gain_usd = 0;
    return job;
  }

  const actions: Record<string, unknown>[] = plan.inputs.map((u) => ({
    type: "spend_utxo",
    txid: u.txid,
    vout: u.vout,
  }));
  actions.push({ type: "consolidate_to", address: plan.destination });

  const sim = await buildAndSimulateTx({
    chain: plan.chain,
    wallet_id: plan.wallet_id,
    actions,
  });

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