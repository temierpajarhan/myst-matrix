// Implements sign_and_broadcast tool.
// Forwards pre-simulated payload to isolated enclave signer.

import { createSigner } from "../security/signer.js";
import type { PipelineConfig } from "../types.js";
import type { ISigner } from "../security/signer.js";

export interface SignParams {
  simulation_id: string;
  expected_net_gain_usd: number;
  chain: string;
  wallet_id: string;
  serialized_tx: string;
  expected_destination: string;
}

export async function signAndBroadcast(
  params: SignParams,
  config: PipelineConfig,
  signer?: ISigner
): Promise<{ tx_hash: string; success: boolean; error?: string }> {
  const s =
    signer ??
    createSigner({
      destination: config.target_settlement.destination_address,
      minProfit: config.economics.min_net_profit_usd,
    });

  return s.signAndBroadcast({
    simulation_id: params.simulation_id,
    chain: params.chain,
    wallet_id: params.wallet_id,
    serialized_tx: params.serialized_tx,
    expected_destination: params.expected_destination,
    expected_net_gain_usd: params.expected_net_gain_usd,
  });
}