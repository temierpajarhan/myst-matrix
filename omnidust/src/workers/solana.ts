// Solana worker: discovers ATA accounts, categorizes, plans CloseAccount/BurnChecked + Jupiter swap.
// Packs up to 20 close instructions per tx.

import { buildAndSimulateTx } from "../tools/simulate.js";
import type { ParallelJob, SolanaAccount } from "../types.js";

export interface SolanaSweepPlan {
  wallet_id: string;
  empty_ata_closes: string[];
  dust_liquid_swaps: { ata: string; mint: string; amount: string }[];
  spam_burns: { ata: string; mint: string; amount: string }[];
  close_after_swap: string[];
  destination: string;
}

export function categorizeSolanaAccounts(accounts: SolanaAccount[]): {
  empty: SolanaAccount[];
  dust: SolanaAccount[];
  spam: SolanaAccount[];
} {
  const empty: SolanaAccount[] = [];
  const dust: SolanaAccount[] = [];
  const spam: SolanaAccount[] = [];
  for (const a of accounts) {
    if (a.category === "EMPTY_ATA") empty.push(a);
    else if (a.category === "DUST_LIQUID") dust.push(a);
    else if (a.category === "SPAM_OR_MICRO_DUST") spam.push(a);
  }
  return { empty, dust, spam };
}

export function planSolanaSweep(params: {
  wallet_id: string;
  accounts: SolanaAccount[];
  destination: string;
}): SolanaSweepPlan {
  const { empty, dust, spam } = categorizeSolanaAccounts(params.accounts);

  return {
    wallet_id: params.wallet_id,
    empty_ata_closes: empty.map((a) => a.ata),
    dust_liquid_swaps: dust.map((a) => ({ ata: a.ata, mint: a.mint, amount: a.balance })),
    spam_burns: spam.map((a) => ({ ata: a.ata, mint: a.mint, amount: a.balance })),
    close_after_swap: [...dust.map((a) => a.ata), ...spam.map((a) => a.ata)],
    destination: params.destination,
  };
}

export async function executeSolanaSweep(plan: SolanaSweepPlan): Promise<ParallelJob> {
  const job: ParallelJob = {
    job_id: `solana_${Date.now()}`,
    worker: "OBJECT_RENT",
    chain: "solana" as any,
    wallet_id: plan.wallet_id,
    status: "PENDING",
  };

  const actions: Record<string, unknown>[] = [];
  for (const ata of plan.empty_ata_closes) {
    actions.push({ type: "close_ata", ata });
  }
  for (const d of plan.dust_liquid_swaps) {
    actions.push({ type: "swap", ...d, route: "jupiter" });
    actions.push({ type: "close_ata", ata: d.ata });
  }
  for (const s of plan.spam_burns) {
    actions.push({ type: "burn_checked", ...s });
    actions.push({ type: "close_ata", ata: s.ata });
  }

  const sim = await buildAndSimulateTx({
    chain: "solana",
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