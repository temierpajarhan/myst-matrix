// Orchestrator: runs a tick cycle, dispatches 4 workers in parallel,
// collects results, emits CyclePlan JSON. Implements NetGain gating and deferred queue.

import { loadConfig } from "../config.js";
import { discoverAssetsAndStates } from "../tools/discover.js";
import { securityScreenToken } from "../security/screening.js";
import { planUtxoSweep, executeUtxoSweep } from "../workers/utxo.js";
import { planSolanaSweep, executeSolanaSweep } from "../workers/solana.js";
import {
  planSuiSweep,
  planAptosSweep,
  executeObjectRentJob,
} from "../workers/sui_aptos.js";
import { planEvmSweep, executeEvmSweep } from "../workers/evm.js";
import {
  planCrossChainBridge,
  executeCrossChainBridge,
} from "../workers/crosschain.js";
import type {
  CyclePlan,
  ParallelJob,
  DeferredJob,
  PipelineConfig,
  WalletRef,
} from "../types.js";

export interface OrchestratorContext {
  config: PipelineConfig;
  walletIds: string[];
  // opaque chain list from config/scan
  chains: string[];
}

export function createCycleId(): string {
  return `cycle_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

export async function runTick(ctx: OrchestratorContext): Promise<CyclePlan> {
  const { config, walletIds, chains } = ctx;
  const cycleId = createCycleId();

  // Step 1: discover assets in parallel
  const discovered = await discoverAssetsAndStates({
    wallet_ids: walletIds,
    chains,
    include_empty_rent_accounts: true,
  });

  const parallelJobs: ParallelJob[] = [];
  const deferred: DeferredJob[] = [];
  let reclaimedUsd = 0;
  let compressedInputs = 0;
  let pendingBridgeUsd = 0;

  // Step 2: dispatch workers in parallel based on chain type
  const workerPromises: Promise<ParallelJob[]>[] = [];

  // UTXO worker: UTXO chains
  const utxoChains = chains.filter((c) =>
    ["bitcoin", "litecoin", "dogecoin", "bitcoin-cash", "kaspa", "cardano", "nervos", "ergo"].includes(c)
  );
  if (utxoChains.length > 0) {
    workerPromises.push(
      (async () => {
        const jobs: ParallelJob[] = [];
        for (const chain of utxoChains) {
          for (const wid of walletIds) {
            const d = discovered.find((x) => x.wallet_id === wid && x.chain === chain);
            const utxos = d?.utxos ?? [];
            const plan = await planUtxoSweep({
              chain,
              wallet_id: wid,
              utxos: utxos as any,
              btc_max_fee_sat_vb: config.economics.btc_max_fee_sat_vb,
              destination: config.target_settlement.destination_address,
            });
            const job = await executeUtxoSweep(plan);
            jobs.push(job);
            if (job.status === "DEFERRED") {
              deferred.push({
                job_id: job.job_id,
                reason: "DEFERRED_WAIT_LOW_FEE",
                chain: chain as any,
                wallet_id: wid,
              });
            }
            if (job.net_gain_usd) reclaimedUsd += job.net_gain_usd;
            compressedInputs += plan.inputs?.length ?? 0;
          }
        }
        return jobs;
      })()
    );
  }

  // Object rent worker: Solana
  if (chains.includes("solana")) {
    workerPromises.push(
      (async () => {
        const jobs: ParallelJob[] = [];
        for (const wid of walletIds) {
          const d = discovered.find((x) => x.wallet_id === wid && x.chain === "solana");
          const accounts = d?.solana_accounts ?? [];
          const plan = planSolanaSweep({
            wallet_id: wid,
            accounts: accounts as any,
            destination: config.target_settlement.destination_address,
          });
          const job = await executeSolanaSweep(plan);
          jobs.push(job);
          if (job.status === "DEFERRED") {
            deferred.push({
              job_id: job.job_id,
              reason: "ACCUMULATE_FOR_BATCH",
              chain: "solana" as any,
              wallet_id: wid,
            });
          }
          if (job.net_gain_usd) reclaimedUsd += job.net_gain_usd;
        }
        return jobs;
      })()
    );
  }

  // Object rent worker: Sui
  if (chains.includes("sui")) {
    workerPromises.push(
      (async () => {
        const jobs: ParallelJob[] = [];
        for (const wid of walletIds) {
          const { actions } = await planSuiSweep({
            wallet_id: wid,
            destination: config.target_settlement.destination_address,
          });
          const job = await executeObjectRentJob("sui", wid, actions);
          jobs.push(job);
          if (job.net_gain_usd) reclaimedUsd += job.net_gain_usd;
        }
        return jobs;
      })()
    );
  }

  // Object rent worker: Aptos
  if (chains.includes("aptos")) {
    workerPromises.push(
      (async () => {
        const jobs: ParallelJob[] = [];
        for (const wid of walletIds) {
          const { actions } = await planAptosSweep({
            wallet_id: wid,
            destination: config.target_settlement.destination_address,
          });
          const job = await executeObjectRentJob("aptos", wid, actions);
          jobs.push(job);
          if (job.net_gain_usd) reclaimedUsd += job.net_gain_usd;
        }
        return jobs;
      })()
    );
  }

  // EVM worker
  const evmChains = chains.filter((c) =>
    ["base", "arbitrum", "optimism", "ethereum", "polygon", "bsc", "avalanche"].includes(c)
  );
  if (evmChains.length > 0) {
    workerPromises.push(
      (async () => {
        const jobs: ParallelJob[] = [];
        for (const chain of evmChains) {
          for (const wid of walletIds) {
            const d = discovered.find((x) => x.wallet_id === wid && x.chain === chain);
            const balances = (d?.evm_balances?.[0] ?? {
              chain_id: 0,
              address: "",
              native_balance: "0",
              tokens: [],
            }) as any;
            const plan = await planEvmSweep({
              chain,
              chain_id: balances.chain_id ?? 0,
              wallet_id: wid,
              balances,
              sponsor_wallet_id: wid, // donor = self in stub
              trusted_sweeper: "0xTRUSTED_BATCH_SWEEPER_ADDRESS",
              min_profit_usd: config.economics.min_net_profit_usd,
            });
            const job = await executeEvmSweep(plan);
            jobs.push(job);
            if (job.status === "DEFERRED") {
              deferred.push({
                job_id: job.job_id,
                reason: "ACCUMULATE_FOR_BATCH",
                chain: chain as any,
                wallet_id: wid,
              });
            }
            if (job.net_gain_usd) reclaimedUsd += job.net_gain_usd;
          }
        }
        return jobs;
      })()
    );
  }

  // Cross-chain worker: bridge aggregated pools
  // (stub: single bridge plan per chain pair)
  workerPromises.push(
    (async () => {
      const jobs: ParallelJob[] = [];
      const poolUsd = 20; // stub pending bridge pool
      if (poolUsd >= config.economics.bridge_batch_threshold_usd) {
        pendingBridgeUsd = poolUsd;
        const plan = await planCrossChainBridge({
          from_chain: "base",
          to_chain: config.target_settlement.chain,
          from_asset: "USDC",
          to_asset: config.target_settlement.asset,
          pool_balance_usd: poolUsd,
          threshold_usd: config.economics.bridge_batch_threshold_usd,
          max_bridge_fee_percent: config.economics.max_bridge_fee_percent,
          amount_atomic: String(poolUsd * 1e6),
        });
        const job = await executeCrossChainBridge(plan);
        jobs.push(job);
        if (job.net_gain_usd) reclaimedUsd += 0; // bridge doesn't reclaim, moves value
      }
      return jobs;
    })()
  );

  // Await all workers in parallel
  const results = await Promise.all(workerPromises);
  for (const r of results) {
    parallelJobs.push(...r);
  }

  const cyclePlan: CyclePlan = {
    cycle_id: cycleId,
    parallel_jobs: parallelJobs,
    deferred_queue_updates: deferred,
    telemetry_summary: {
      reclaimed_usd: Math.round(reclaimedUsd * 10000) / 10000,
      compressed_inputs: compressedInputs,
      pending_bridge_usd: pendingBridgeUsd,
    },
  };

  return cyclePlan;
}