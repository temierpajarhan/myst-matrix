// Background balance watcher. Runs while the computer/Desktop is on.
// Deterministic and read-only: it checks balances every 15 minutes and logs the result.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const INTERVAL_MS = 15 * 60 * 1000;
const logPath = path.resolve("wallet/history.log");

function log(line) {
  const entry = `[${new Date().toISOString()}] ${line}\n`;
  fs.appendFileSync(logPath, entry);
  console.log(entry.trim());
}

function runOnce() {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, ["wallet/check-balances.mjs"], {
      cwd: process.cwd(),
      stdio: ["ignore", "pipe", "pipe"],
    });
    let out = "";
    child.stdout.on("data", (d) => (out += d));
    child.on("close", (code) => {
      const match = out.match(/Non-zero networks: (\d+)/);
      log(`check exit=${code} nonZero=${match ? match[1] : "?"}`);
      resolve();
    });
    child.on("error", (e) => {
      log(`check spawn error: ${e.message}`);
      resolve();
    });
  });
}

log("watcher started, interval=15m");
await runOnce();
setInterval(runOnce, INTERVAL_MS);
