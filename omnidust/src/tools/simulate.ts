// Implements build_and_simulate_tx tool.
// Builds deterministic payload and runs dry-run simulation.

import type { SimulationResult, NetGainResult } from "../types.js";

export interface BuildSimulateParams {
  chain: string;
  wallet_id: string;
  sponsor_wallet_id?: string;
  actions: Record<string, unknown>[];
}

export function calculateNetGain(input: {
  asset_value_usd: number;
  reclaimed_rent_usd: number;
  source_tx_fee_usd: number;
  swap_slippage_usd: number;
  bridge_fee_usd: number;
}): NetGainResult {
  const net_gain_usd =
    input.asset_value_usd +
    input.reclaimed_rent_usd -
    (input.source_tx_fee_usd + input.swap_slippage_usd + input.bridge_fee_usd);

  return {
    ...input,
    net_gain_usd,
    profitable: net_gain_usd > 0,
  };
}

export async function buildAndSimulateTx(
  params: BuildSimulateParams
): Promise<SimulationResult> {
  // In production: construct PSBT / VersionedTx / EIP-7702 0x04 / Aptos txn,
  // then run dry-run via RPC (eth_call, solana simulateTransaction, etc.)

  // Stub simulation
  const simulationId = `sim_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

  // Example NetGain calc (would use real values from params/actions)
  const netGain = calculateNetGain({
    asset_value_usd: 1.0,
    reclaimed_rent_usd: 0.0,
    source_tx_fee_usd: 0.1,
    swap_slippage_usd: 0.01,
    bridge_fee_usd: 0.0,
  });

  const success = netGain.profitable;

  return {
    simulation_id: simulationId,
    success,
    gas_estimate: "21000",
    revert_reason: success ? undefined : "SIMULATION_FAILED",
    net_gain: netGain,
  };
}