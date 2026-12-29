// Shared types for the OmniDust pipeline.
// These types define the control-plane data structures that the LLM orchestrator
// and workers operate on. Private keys never appear here.

export type Chain =
  | "base"
  | "arbitrum"
  | "optimism"
  | "ethereum"
  | "polygon"
  | "bsc"
  | "avalanche"
  | "solana"
  | "sui"
  | "aptos"
  | "bitcoin"
  | "cardano"
  | "nervos"
  | "ergo"
  | "cosmos";

export type Asset = "USDC" | "ETH" | "SOL" | "BTC" | "USDT" | "NATIVE";

export interface WalletRef {
  wallet_id: string; // opaque identifier, never a private key
  chains: Chain[];
}

export interface TargetSettlement {
  chain: Chain;
  asset: Asset;
  destination_address: string; // hardcoded in signer, never from LLM
}

export interface Economics {
  min_net_profit_usd: number;
  min_gas_reserve_ratio: number;
  bridge_batch_threshold_usd: number;
  max_bridge_fee_percent: number;
  btc_max_fee_sat_vb: number;
}

export interface SecurityConfig {
  require_tx_simulation: boolean;
  block_unverified_approvals: boolean;
  eip7702_clear_delegation_after_sweep: boolean;
  allowed_routers: string[];
}

export interface PipelineConfig {
  pipeline_name: string;
  mode: string;
  tick_interval_sec: number;
  target_settlement: TargetSettlement;
  economics: Economics;
  security: SecurityConfig;
}

export interface Utxo {
  txid: string;
  vout: number;
  value_sat: number;
  address: string;
  derivation_path: string;
  script_type: string;
}

export interface SolanaAccount {
  address: string;
  mint: string;
  balance: string;
  ata: string;
  category: "EMPTY_ATA" | "DUST_LIQUID" | "SPAM_OR_MICRO_DUST";
}

export interface EvmBalance {
  chain_id: number;
  address: string;
  native_balance: string;
  tokens: { address: string; balance: string; symbol: string }[];
}

export interface DiscoveredAssets {
  wallet_id: string;
  chain: Chain;
  utxos?: Utxo[];
  solana_accounts?: SolanaAccount[];
  evm_balances?: EvmBalance[];
  sui_objects?: unknown[];
  aptos_coins?: unknown[];
}

export interface NetGainResult {
  asset_value_usd: number;
  reclaimed_rent_usd: number;
  source_tx_fee_usd: number;
  swap_slippage_usd: number;
  bridge_fee_usd: number;
  net_gain_usd: number;
  profitable: boolean;
}

export interface SimulationResult {
  simulation_id: string;
  success: boolean;
  gas_estimate: string;
  revert_reason?: string;
  net_gain?: NetGainResult;
}

export interface TokenScreenResult {
  chain: string;
  token_address: string;
  is_honeypot: boolean;
  transfer_tax_percent: number;
  in_whitelist: boolean;
  liquidity_usd: number;
  approved: boolean;
  reason: string;
}

export interface QuoteResult {
  from_chain: string;
  to_chain: string;
  from_asset: string;
  to_asset: string;
  input_amount: string;
  expected_output: string;
  fee_percent: number;
  route: string;
  provider: string;
}

export interface DeferredJob {
  job_id: string;
  reason: "DEFERRED_WAIT_LOW_FEE" | "ACCUMULATE_FOR_BATCH" | "BELOW_THRESHOLD";
  chain: Chain;
  wallet_id: string;
  retry_after_sec?: number;
}

export interface ParallelJob {
  job_id: string;
  worker: "UTXO" | "OBJECT_RENT" | "EVM" | "CROSSCHAIN";
  chain: Chain;
  wallet_id: string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "DEFERRED";
  net_gain_usd?: number;
}

export interface CyclePlan {
  cycle_id: string;
  parallel_jobs: ParallelJob[];
  deferred_queue_updates: DeferredJob[];
  telemetry_summary: {
    reclaimed_usd: number;
    compressed_inputs: number;
    pending_bridge_usd: number;
  };
}

export type WorkerName = "UTXO" | "OBJECT_RENT" | "EVM" | "CROSSCHAIN";