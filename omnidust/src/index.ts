// Entry point: loads config, runs one tick, prints JSON plan.
// Daemon mode loops every tick_interval_sec.

import { loadConfig } from "./config.js";
import { runTick } from "./orchestrator/index.js";

async function main() {
  const config = loadConfig();
  const walletIds = ["wallet_001"]; // in production: from wallet store
  const chains = [
    "bitcoin",
    "solana",
    "sui",
    "aptos",
    "base",
    "arbitrum",
    "ethereum",
    "polygon",
  ];

  const daemon = process.argv.includes("--daemon");
  const interval = config.tick_interval_sec * 1000;

  const tick = async () => {
    const plan = await runTick({ config, walletIds, chains });
    console.log(JSON.stringify(plan, null, 2));
  };

  await tick();
  if (daemon) {
    setInterval(tick, interval);
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});