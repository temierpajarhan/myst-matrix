#!/usr/bin/env node
// Infinite Goals: фоновый цикл активности.
// Работает постоянно (LaunchAgent, KeepAlive). Каждый тик:
//  1) проверяет ноду MystNodes (процесс + Node UI);
//  2) проверяет расширение Grass (файл состояния Chrome) и доступность api.grass.io;
//  3) раз в 30 минут запускает wallet/check-balances.mjs (18 сетей + G$);
//  4) обновляет loop/state.json (техническое состояние активности) и loop/NEXT.md;
//  5) пишет в loop/activity.log только важные события и периодический отчёт.
// Скрипт не завершается сам. Остановка — только вручную (launchctl bootout / kill).
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const LOOP = path.join(ROOT, "loop");
const STATE = path.join(LOOP, "state.json");
const LOG = path.join(LOOP, "activity.log");
const QUEUE = path.join(LOOP, "queue.json");
const NEXT = path.join(LOOP, "NEXT.md");
const BALANCES = path.join(ROOT, "wallet", "balances.json");
const HIST = path.join(ROOT, "wallet", "history.log");

const TICK_MS = Number(process.env.LOOP_TICK_MS || 5 * 60 * 1000);
const BAL_EVERY_MS = Number(process.env.LOOP_BAL_EVERY_MS || 30 * 60 * 1000);
const NODEUI = "http://127.0.0.1:4449/";
const GRASS_DIR = path.join(
  os.homedir(),
  "Library/Application Support/Google/Chrome/Default/Local Extension Settings/ilehaonighjijnmpnagapkhpcdbhclfg"
);
const GRASS_USER = "3NySiGOQlcDOX3YSJvDjPaqHSjU";

const startedAt = new Date().toISOString();
let state = loadState();
let stopping = false;

function loadState() {
  try {
    return JSON.parse(fs.readFileSync(STATE, "utf8"));
  } catch {
    return {
      loop: "infinite-goals",
      startedAt,
      pid: process.pid,
      tick: 0,
      lastTickAt: null,
      lastBalancesAt: null,
      status: "starting",
      checks: {},
      events: [],
    };
  }
}

function saveState() {
  state.pid = process.pid;
  state.lastTickAt = new Date().toISOString();
  state.updatedAt = state.lastTickAt;
  state.queue = readQueue();
  fs.writeFileSync(STATE, JSON.stringify(state, null, 2) + "\n");
}

function log(line, important = false) {
  const entry = `[${new Date().toISOString()}] ${line}`;
  fs.appendFileSync(LOG, entry + "\n");
  if (important) {
    state.events = state.events || [];
    state.events.push(entry);
    if (state.events.length > 40) state.events = state.events.slice(-40);
    console.log(entry);
  }
}

function readQueue() {
  try {
    return JSON.parse(fs.readFileSync(QUEUE, "utf8"));
  } catch {
    return [];
  }
}

function writeNext() {
  const q = readQueue();
  const pending = q.filter((x) => x.status !== "done");
  const lines = [
    "# Следующие шаги цикла (обновляется автоматически)",
    "",
    `Обновлено: ${new Date().toISOString()}`,
    "",
    "## Очередь",
  ];
  for (const item of pending) {
    lines.push(`- [${item.who || "agent"}] **${item.title}** (id: ${item.id})`);
  }
  lines.push("", "## Как продолжать", "1. Взять первый пункт очереди.", "2. Сделать его доступную часть.", "3. Отметить status=done в loop/queue.json (или добавить новый пункт).", "4. Повторить.");
  fs.writeFileSync(NEXT, lines.join("\n") + "\n");
}

function checkMyst() {
  const pg = spawnSync("pgrep", ["-f", "myst --userspace"], { encoding: "utf8" });
  const pids = (pg.stdout || "").trim().split(/\s+/).filter(Boolean);
  // собственный процесс не считается
  const procs = pids.length;
  return (async () => {
    let nodeui = false;
    try {
      const r = await fetch(NODEUI, { signal: AbortSignal.timeout(4000) });
      nodeui = r.ok;
    } catch {}
    return { procs, pid: pids[0] || null, nodeui };
  })();
}

async function checkGrass() {
  let extLogAgeSec = null;
  let hasAccount = false;
  let newest = null;
  try {
    const files = fs
      .readdirSync(GRASS_DIR)
      .filter((f) => f.endsWith(".log") || f.endsWith(".ldb"))
      .map((f) => {
        const p = path.join(GRASS_DIR, f);
        const st = fs.statSync(p);
        return { p, mtimeMs: st.mtimeMs, size: st.size };
      })
      .filter((f) => f.size > 0)
      .sort((a, b) => b.mtimeMs - a.mtimeMs);
    if (files.length) {
      newest = files[0];
      extLogAgeSec = Math.round((Date.now() - newest.mtimeMs) / 1000);
      const buf = fs.readFileSync(newest.p).subarray(-65536);
      hasAccount = buf.includes(Buffer.from(GRASS_USER));
    }
  } catch {}
  let apiOk = false;
  try {
    const r = await fetch("https://api.grass.io/", { signal: AbortSignal.timeout(6000) });
    apiOk = r.status < 500;
  } catch {}
  const chrome = spawnSync("pgrep", ["-f", "Google Chrome.app/Contents/MacOS/Google Chrome"], { encoding: "utf8" }).stdout;
  return {
    chromeRunning: Boolean((chrome || "").trim()),
    extensionStorageAgeSec: extLogAgeSec,
    accountPresent: hasAccount,
    apiReachable: apiOk,
  };
}

function checkBalances() {
  const started = Date.now();
  const r = spawnSync(process.execPath, [path.join(ROOT, "wallet", "check-balances.mjs")], {
    cwd: ROOT,
    encoding: "utf8",
    timeout: 180000,
  });
  let nonzero = null;
  let nonzeroTokens = null;
  try {
    const txt = fs.readFileSync(BALANCES, "utf8");
    nonzero = (txt.match(/"nonzero": true/g) || []).length;
    nonzeroTokens = nonzero;
  } catch {}
  return { exit: r.status, nonzero, ms: Date.now() - started };
}

function shortNum(v) {
  return v === null || v === undefined ? "?" : String(v);
}

async function tick() {
  state.tick = (state.tick || 0) + 1;
  const now = Date.now();
  const prev = state.checks || {};
  const nextChecks = { ...prev };

  // MystNodes
  const myst = await checkMyst();
  nextChecks.myst = myst;
  const mystChange =
    !prev.myst || prev.myst.procs !== myst.procs || prev.myst.nodeui !== myst.nodeui;

  // Grass
  const grass = await checkGrass();
  nextChecks.grass = grass;
  const grassChange =
    !prev.grass ||
    prev.grass.chromeRunning !== grass.chromeRunning ||
    prev.grass.apiReachable !== grass.apiReachable ||
    prev.grass.accountPresent !== grass.accountPresent;

  // Балансы (раз в 30 минут)
  const lastBal = state.lastBalancesAt ? new Date(state.lastBalancesAt).getTime() : 0;
  let bal = prev.balances || null;
  const needBal = !bal || now - lastBal >= BAL_EVERY_MS;
  if (needBal) {
    bal = checkBalances();
    state.lastBalancesAt = new Date().toISOString();
    nextChecks.balances = bal;
    const prevNonzero = prev.balances ? prev.balances.nonzero : null;
    if (prevNonzero !== null && bal.nonzero !== prevNonzero) {
      mystChange; // no-op
      log(`BALANCE CHANGE: nonZero ${prevNonzero} -> ${bal.nonzero}`, true);
    }
    if (bal.nonzero > 0) log(`FOUND FUNDS: nonZero=${bal.nonzero} (exit=${bal.exit})`, true);
  }

  state.checks = nextChecks;
  state.status = "running";

  if (mystChange) {
    log(
      `MystNodes: procs=${myst.procs} nodeui=${myst.nodeui ? "200" : "DOWN"} pid=${myst.pid || "-"}`,
      true
    );
  }
  if (grassChange) {
    log(
      `Grass: chrome=${grass.chromeRunning} account=${grass.accountPresent} api=${grass.apiReachable} extAgeSec=${shortNum(grass.extensionStorageAgeSec)}`,
      true
    );
  }
  if (!needBal && state.tick % 6 === 1) {
    log(
      `heartbeat tick=${state.tick} myst=${myst.procs ? "up" : "down"}/${myst.nodeui ? "ui-ok" : "ui-down"} grass=${grass.chromeRunning && grass.apiReachable ? "ok" : "degraded"} nonZero=${shortNum(bal && bal.nonzero)}`,
      false
    );
  }

  writeNext();
  saveState();
}

function tickSafe() {
  tick().catch((e) => {
    try {
      log(`tick error: ${e && e.stack ? e.stack.split("\n")[0] : e}`, true);
      state.lastError = String(e);
      state.status = "error";
      saveState();
    } catch {}
  });
}

// --- запуск ---
fs.mkdirSync(LOOP, { recursive: true });
fs.writeFileSync(LOOP + "/.pid", String(process.pid));
log(`infinite loop started pid=${process.pid} tick=${Math.round(TICK_MS / 1000)}s balancesEvery=${Math.round(BAL_EVERY_MS / 60000)}m`, true);
state.startedAt = startedAt;
state.status = "running";
writeNext();
tickSafe();
const timer = setInterval(() => {
  if (!stopping) tickSafe();
}, TICK_MS);

function shutdown() {
  stopping = true;
  clearInterval(timer);
  try {
    log(`infinite loop stopped pid=${process.pid} tick=${state.tick}`, true);
    state.status = "stopped";
    saveState();
  } catch {}
  process.exit(0);
}
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
