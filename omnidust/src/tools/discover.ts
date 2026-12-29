// Implements discover_assets_and_states tool.
// Scans UTXO, EVM, Solana, Sui, Aptos by wallet_id.

import type { DiscoveredAssets, Chain } from "../types.js";

export interface DiscoverParams {
  wallet_ids: string[];
  chains: string[];
  include_empty_rent_accounts: boolean;
}

export async function discoverAssetsAndStates(
  params: DiscoverParams
): Promise<DiscoveredAssets[]> {
  const results: DiscoveredAssets[] = [];

  for (const walletId of params.wallet_ids) {
    for (const chain of params.chains) {
      const result: DiscoveredAssets = {
        wallet_id: walletId,
        chain: chain as Chain,
      };

      // In production: call RPCs per chain type.
      // UTXO chains
      if (["bitcoin", "litecoin", "dogecoin", "bitcoin-cash", "kaspa"].includes(chain)) {
        result.utxos = []; // stub: would fetch via RPC
      }
      // Solana
      if (chain === "solana") {
        result.solana_accounts = []; // stub
      }
      // EVM
      if (["base", "arbitrum", "optimism", "ethereum", "polygon", "bsc"].includes(chain)) {
        result.evm_balances = []; // stub: Multicall3 batch
      }
      // Sui
      if (chain === "sui") {
        result.sui_objects = []; // stub
      }
      // Aptos
      if (chain === "aptos") {
        result.aptos_coins = []; // stub
      }

      results.push(result);
    }
  }

  return results;
}