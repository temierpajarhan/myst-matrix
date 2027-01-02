#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { execFileSync, spawn } from "node:child_process";
import http from "node:http";
import crypto from "node:crypto";

const ROOT = process.cwd();
const LOOP = path.join(ROOT, "loop");
const STATE_FILE = path.join(LOOP, "state.json");
const ACTIVITY = path.join(LOOP, "activity.log");
const NEXT_FILE = path.join(LOOP, "NEXT.md");
const QUEUE_FILE = path.join(LOOP, "queue.json");
const PASSPHRASE_FILE = path.join(process.env.HOME || "", ".radicle-passphrase");
const LAYER1_DIR = path.join(LOOP, "layer1");
const MAX_LOG_BYTES = 10 * 1024 * 1024;
const MYST_BIN = process.env.MYST_BIN || path.join(process.env.HOME || "", ".mystnodes-new-bin", "myst");
const MYST_DATA_DIR = process.env.MYST_DATA_DIR || path.join(process.env.HOME || "", ".mysterium-node");
const MYST_IDENTITY = process.env.MYST_PROVIDER_ID || "0x6b26f9ed814d678f00cb4d62155978e04c538820";

fs.mkdirSync(LOOP, { recursive: true });

function now() { return new Date().toISOString(); }

function readJson(p, fallback) {
  try { return JSON.parse(fs.readFileSync(p, "utf8")); } catch { return fallback; }
}

function writeJson(p, v) {
  fs.writeFileSync(p, JSON.stringify(v, null, 2) + "\n");
}

function loadStateKey() {
  if (process.env.STATE_KEY) return process.env.STATE_KEY.trim();
  try {
    const envFile = path.join(process.env.HOME || "", ".env");
    const m = fs.readFileSync(envFile, "utf8").match(/^STATE_KEY=(.+)$/m);
    if (m) return m[1].trim();
  } catch {}
  return "";
}

function appendLog(line) {
  fs.appendFileSync(ACTIVITY, line + "\n");
}

// Hard log limit: 10 MB per file. launchd keeps stdout/stderr open, so those
// are truncated in place; plain append logs rotate to one .1 archive.
function rotateLog(file, maxBytes = MAX_LOG_BYTES) {
  try {
    if (!fs.existsSync(file)) return;
    if (fs.statSync(file).size <= maxBytes) return;
    const base = path.basename(file);
    if (base === "stdout.log" || base === "stderr.log") {
      fs.truncateSync(file, 0);
    } else {
      try { fs.renameSync(file, file + ".1"); } catch { fs.truncateSync(file, 0); }
      fs.writeFileSync(file, "");
    }
  } catch {}
}

function rotateLoopLogs() {
  for (const name of ["activity.log", "seed-replicator.log", "stdout.log", "stderr.log"]) {
    rotateLog(path.join(LOOP, name));
  }
  // Keep at most one rotated archive for the append logs.
  for (const name of ["activity.log.1", "seed-replicator.log.1"]) {
    const p = path.join(LOOP, name);
    try { if (fs.existsSync(p) && fs.statSync(p).size > MAX_LOG_BYTES) fs.truncateSync(p, 0); } catch {}
  }
}

function layer1PlatformAsset() {
  if (process.platform === "darwin" && process.arch === "arm64") return "layer1-release-macos-arm64.tar.gz";
  if (process.platform === "darwin") return "layer1-release-macos-x64.tar.gz";
  if (process.platform === "linux" && process.arch === "x64") return "layer1-release-linux-amd64.tar.gz";
  return null;
}

function findLayer1Bridge() {
  const candidates = [
    process.env.LAYER1_BRIDGE,
    path.join(ROOT, "matrix", "layer1", "target", "release", "layer1-bridge"),
    path.join(ROOT, "matrix", "layer1", "target", "aarch64-apple-darwin", "release", "layer1-bridge"),
    path.join(LAYER1_DIR, "layer1-bridge"),
    "/opt/layer1/layer1-bridge",
  ].filter(Boolean);
  for (const p of candidates) {
    try {
      if (fs.existsSync(p)) { fs.accessSync(p, fs.constants.X_OK); return p; }
    } catch {}
  }
  return null;
}

function ensureLayer1() {
  let bridge = findLayer1Bridge();
  if (bridge) return bridge;
  const asset = layer1PlatformAsset();
  if (!asset) return null;
  fs.mkdirSync(LAYER1_DIR, { recursive: true });
  const repo = process.env.LAYER1_RELEASE_REPO || "temierpajarhan/myst-matrix";
  const url = `https://github.com/${repo}/releases/download/layer1-latest/${asset}`;
  const tgz = path.join(LAYER1_DIR, asset);
  const dl = run("curl", ["-fsSL", "--retry", "2", "--max-time", "180", url, "-o", tgz], { timeout: 200000 });
  if (!dl.ok) return null;
  run("tar", ["-C", LAYER1_DIR, "-xzf", tgz], { timeout: 60000 });
  try { fs.unlinkSync(tgz); } catch {}
  try { fs.chmodSync(path.join(LAYER1_DIR, "layer1-bridge"), 0o755); } catch {}
  bridge = findLayer1Bridge();
  return bridge;
}

// Live Polygon JSON-RPC probe. RPC_PROXY wins when set; otherwise a free
// public endpoint. rpc_ok is now its own feed field, so a healthy Polygon RPC
// keeps CfC in SILENCE even when the Ocean Node stream is down.
function rpcEndpoints() {
  const list = [];
  const add = (u) => { if (u && !list.includes(u)) list.push(u); };
  if (process.env.RPC_PROXY) add(process.env.RPC_PROXY);
  if (process.env.POLYGON_RPC_URL) add(process.env.POLYGON_RPC_URL);
  if (process.env.META_ACTOR_URL) add(process.env.META_ACTOR_URL.replace(/\/$/, "") + "/rpc");
  add("https://polygon-bor-rpc.publicnode.com");
  add("https://polygon.drpc.org");
  add("https://1rpc.io/matic");
  return list;
}

function probeRpc() {
  for (const url of rpcEndpoints()) {
    const started = Date.now();
    const r = run("curl", ["-sS", "--max-time", "4", "-H", "content-type: application/json",
      "--data", '{"jsonrpc":"2.0","id":1,"method":"eth_blockNumber","params":[]}', url], { timeout: 6000 });
    const rtt = Date.now() - started;
    if (!r.ok) continue;
    try {
      const parsed = JSON.parse(r.out || "{}");
      if (parsed && typeof parsed.result === "string" && parsed.result.startsWith("0x")) {
        return { ok: true, url, rtt_ms: Math.max(1, rtt) };
      }
    } catch {}
  }
  return { ok: false, url: null, rtt_ms: 1500 };
}

// Live Ocean Node health probe: independent from the Polygon RPC flag.
function oceanEndpoints() {
  const raw = process.env.OCEAN_HEALTH_URL || "http://127.0.0.1:8000";
  return raw.split(",").map((u) => u.trim().replace(/\/$/, "")).filter(Boolean);
}

function probeOcean() {
  for (const base of oceanEndpoints()) {
    const r = run("curl", ["-sS", "--max-time", "2", base + "/"], { timeout: 3000 });
    if (!r.ok) continue;
    try {
      const p = JSON.parse(r.out || "{}");
      if (p && typeof p === "object" && ["version", "nodeId", "id", "providerAddress", "software"].some((k) => k in p)) {
        return { ok: true, url: base };
      }
    } catch {}
  }
  return { ok: false, url: null };
}

// DNS tail monitoring: measure actual resolve time for key domains.
function probeDns() {
  const r = run("python3", ["-c", "import sys,json; sys.path.insert(0,'matrix'); import probe; print(json.dumps(probe.dns_resolve_times()))"], { timeout: 10000 });
  try { return JSON.parse(r.out || "{}"); } catch { return {}; }
}

// p99 tail latency + session velocity (d_sessions/dt) for Proof of Silence.
const RTT_SAMPLES = [];
function recordRtt(ms) { RTT_SAMPLES.push(Number(ms)||0); if (RTT_SAMPLES.length > 200) RTT_SAMPLES.shift(); }
function p99Rtt() {
  if (!RTT_SAMPLES.length) return 0;
  const xs = [...RTT_SAMPLES].sort((a,b)=>a-b);
  const idx = Math.min(xs.length-1, Math.max(0, Math.ceil(0.99*xs.length)-1));
  return xs[idx];
}
function sessionDelta(prev, curr) { return (Number(curr)||0) - (Number(prev)||0); }
function proofOfSilence(activeSessions, p99, dSessionsDt) {
  const silence = (dSessionsDt > 0) || (p99 >= 250);
  return { proof_of_silence: silence, background_activity_pct: silence ? 0.0 : 100.0,
           revenue_traffic_pct: 100.0, p99_rtt_ms: p99, d_sessions_dt: dSessionsDt,
           active_sessions: activeSessions };
}

function runSwarmTick(state) {
  const bridge = ensureLayer1();
  if (!bridge) {
    state.layer1 = { ok: false, ranAt: now(), error: "layer1-bridge unavailable for this platform" };
    return null;
  }
  const nodeId = state.myst?.identity || "local-node";
  const rpc = probeRpc();
  recordRtt(rpc.rtt_ms);
  const ocean = probeOcean();
  const input = JSON.stringify({
    myst_quality: state.myst?.identity ? 1 : 0,
    myst_nat: 1,
    ocean_alive: ocean.ok ? 1 : 0,
    rpc_ok: rpc.ok ? 1 : 0,
    rpc_rtt_ms: rpc.rtt_ms,
    loss_pct: rpc.ok ? 1 : 40,
    ttl_left_s: 3600,
  });
  fs.mkdirSync(LAYER1_DIR, { recursive: true });
  const stateFile = path.join(LAYER1_DIR, `cfc_state-${nodeId}.bin`);
  const bridgeDir = path.dirname(bridge);
  const cwasm = [path.join(bridgeDir, "cfc_granule.cwasm"),
                 path.join(LAYER1_DIR, "cfc_granule.cwasm")].find((p) => fs.existsSync(p));
  const wasm = [path.join(bridgeDir, "cfc_granule.wasm"),
                path.join(LAYER1_DIR, "cfc_granule.wasm")].find((p) => fs.existsSync(p));
  const args = ["--op", "swarm-tick", "--node-id", nodeId, "--input", input];
  // The granule state needs a matching .cwasm; without it run a stateless tick.
  if (cwasm) {
    args.push("--state-file", stateFile, "--cwasm", cwasm);
    if (wasm) args.push("--wasm", wasm);
  }
  const r = run(bridge, args, { timeout: 30000 });
  let parsed = null;
  if (r.ok) { try { parsed = JSON.parse(r.out || "{}"); } catch {} }
  const prevCap = state.layer1?.metaCapsule || state.metaCapsule || null;
  state.layer1 = {
    ok: r.ok,
    ranAt: now(),
    bridge,
    stateFile,
    rpc: { ok: rpc.ok, url: rpc.url, rtt_ms: rpc.rtt_ms },
    ocean,
    tick: parsed ? {
      decision: parsed.decision ?? null,
      mode: parsed.mode ?? null,
      gen: parsed.gen ?? null,
      pcd_digest: parsed.pcd_digest ?? null,
      feed_mismatch: parsed.feed_mismatch ?? null,
    } : null,
    metaCapsule: prevCap,
    output: r.ok ? (r.out || "").slice(0, 300) : null,
    error: r.ok ? null : (r.out || r.err || "swarm-tick failed").slice(0, 240),
  };
  if (r.ok) appendLog(`[${now()}] tick ${state.tick}: swarm-tick ok state=${path.basename(stateFile)} rpc=${rpc.ok ? rpc.rtt_ms + "ms" : "down"} ocean=${ocean.ok} decision=${parsed?.decision ?? "?"} gen=${parsed?.gen ?? "?"} mode=${parsed?.mode ?? "?"}`);
  else appendLog(`[${now()}] tick ${state.tick}: swarm-tick failed: ${String(r.out || r.err || "").slice(0, 240)}`);
  return parsed;
}

function activeMystSessions() {
  const auth = tequilapiAuth().Authorization;
  const args = ["-sS", "--max-time", "3"];
  if (auth) args.push("-H", `Authorization: ${auth}`);
  args.push("http://127.0.0.1:4050/sessions");
  const r = run("curl", args, { timeout: 5000 });
  if (!r.ok) return null;
  try {
    const d = JSON.parse(r.out || "{}");
    const items = Array.isArray(d) ? d : (d.items || []);
    return Array.isArray(items) ? items.length : null;
  } catch { return null; }
}

// Publish the live meta-capsule/v1 + encrypted cfc_state snapshot to nostr://
// (kind:30078) on a gen shift, or in a low-load pause (Zero-Jitter QoS: only
// with 0 active client sessions).
function maybePublishMetaCapsule(state, tick) {
  if (!tick || !tick.pcd_digest || !tick.gen) return;
  const prev = state.metaCapsule || {};
  if (Date.now() - (prev.attemptMs || 0) < 15 * 60 * 1000) return;
  const genChanged = Number(tick.gen) !== Number(prev.gen);
  const initial = !prev.at;
  const sessions = activeMystSessions();
  let reason = null;
  if (initial) reason = "initial";
  else if (genChanged && Date.now() - (prev.lastAtMs || 0) >= 3600 * 1000) reason = "gen_change";
  else if (Date.now() - (prev.lastAtMs || 0) > 6 * 3600 * 1000 && (sessions === 0 || sessions === null)) reason = "low_load_pause";
  if (!reason) return;
  const nodeId = state.myst?.identity || MYST_IDENTITY;
  const tickFile = path.join("/tmp", `myst-tick-${process.pid}-${state.tick}.json`);
  fs.writeFileSync(tickFile, JSON.stringify(tick));
  const env = { ...process.env, STATE_KEY: loadStateKey() };
  const r = run("python3", [path.join(ROOT, "scripts", "publish_meta_capsule.py"),
    "--node-id", nodeId, "--state-dir", LAYER1_DIR, "--tick-json", tickFile], { timeout: 90000, env });
  try { fs.unlinkSync(tickFile); } catch {}
  let res = null;
  if (r.out) { try { res = JSON.parse(r.out); } catch {} }
  const rec = { ...prev, attemptedAt: now(), attemptMs: Date.now(), reason, sessions, error: null };
  if (res && res.ok) {
    Object.assign(rec, {
      at: now(), lastAtMs: Date.now(), gen: res.gen, pcd_digest: res.pcd_digest,
      event_id: res.event_id, pubkey: res.pubkey, relays_ok: res.relays_ok,
      relays_total: res.relays_total, relays: res.relays, workerd: res.workerd,
      cfc_state: res.cfc_state, state_bundle: res.state_bundle, settle_guard: res.settle_guard,
    });
    appendLog(`[${now()}] tick ${state.tick}: meta-capsule published reason=${reason} gen=${res.gen} event=${res.event_id} relays=${res.relays_ok}/${res.relays_total} bundle=${res.state_bundle?.file || "?"} sha=${String(res.cfc_state?.sha256 || "").slice(0, 16)}`);
  } else {
    rec.error = (res && res.error) || r.err || (r.out || "publish failed").slice(0, 200);
    appendLog(`[${now()}] tick ${state.tick}: meta-capsule publish failed reason=${reason}: ${String(rec.error).slice(0, 180)}`);
  }
  state.metaCapsule = rec;
  if (state.layer1) state.layer1.metaCapsule = rec;
}

// Auto trigger for serial seeding (swarm-seed -> node-02) when funds or a
// fresh external quota make QuotaNavigator ready. The first observation arms
// the trigger; a false -> true transition launches it without config edits.
function maybeAutoSwarmSeed(state) {
  const seedStatePath = path.join(LOOP, "seed-trigger-state.json");
  const prev = readJson(seedStatePath, {});
  if (prev.checkedMs && Date.now() - prev.checkedMs < 30 * 60 * 1000) return;
  const parent = state.myst?.identity || MYST_IDENTITY;
  const r = run("python3", [path.join(ROOT, "matrix", "orchestrator.py"), "--auto-seed-plan", "--parent", parent, "--child", "node-02"], { timeout: 30000 });
  let plan = null;
  try { plan = JSON.parse(r.out || "{}"); } catch {}
  const rec = {
    checkedMs: Date.now(), checkedAt: now(), parent, child: "node-02",
    ready: !!(plan && plan.should_seed), funds_ready: !!(plan && plan.funds_ready),
    quota_ready: !!(plan && plan.quota_ready), required_myst: plan ? plan.required_myst : null,
    confirmed_balance_myst: plan ? plan.confirmed_balance_myst : null,
    quotas: plan && plan.quota ? plan.quota.quotas : null, command: plan ? plan.command : null,
    triggered: prev.triggered === true, lastTriggeredAt: prev.lastTriggeredAt || null,
    triggeredAt: prev.triggeredAt || null, triggerResult: prev.triggerResult || null,
    baseline: prev.ready === undefined,
    error: plan && plan.ok ? null : (r.err || "auto-seed-plan failed").slice(0, 200),
  };
  // Latch: launch once when ready && !triggered, then record the outcome.
  if (rec.ready && !prev.triggered && rec.command) {
    try {
      const rr = run("python3", rec.command.slice(1), { timeout: 180000,
        env: { STATE_KEY: loadStateKey() } });
      rec.triggered = true;
      rec.triggeredAt = now();
      rec.lastTriggeredAt = now();
      rec.triggerResult = (rr.ok ? (rr.out || "ok") : (rr.err || "failed")).slice(0, 500);
      appendLog(`[${now()}] tick ${state.tick}: auto swarm-seed -> node-02 launched (ready && !triggered, parent=${parent}) result=${rec.triggerResult.slice(0, 180)}`);
      if (!rr.ok) rec.error = (rr.err || "auto-seed failed").slice(0, 200);
    } catch (e) { rec.error = String(e).slice(0, 160); }
  } else if (rec.baseline) {
    appendLog(`[${now()}] tick ${state.tick}: auto swarm-seed armed (ready=${rec.ready} funds=${rec.funds_ready} quota=${rec.quota_ready} parent=${parent} child=node-02)`);
  }
  writeJson(seedStatePath, rec);
}

function run(cmd, args, opts = {}) {
  try {
    const out = execFileSync(cmd, args, {
      encoding: "utf8",
      timeout: opts.timeout || 30000,
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, ...(opts.env || {}) },
      cwd: opts.cwd || ROOT,
    });
    return { ok: true, out: (out || "").trim() };
  } catch (e) {
    return {
      ok: false,
      out: (e && e.stdout ? e.stdout.toString() : "").trim(),
      err: (e && (e.stderr || e.message) || "").toString().trim().slice(0, 300),
    };
  }
}

function httpGet(url, timeout = 3000) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout }, (res) => {
      let b = "";
      res.on("data", (d) => (b += d));
      res.on("end", () => resolve({ status: res.statusCode, body: b.slice(0, 400) }));
    });
    req.on("error", (e) => resolve({ status: 0, error: e.message }));
    req.on("timeout", () => { req.destroy(); resolve({ status: 0, error: "timeout" }); });
  });
}

function httpJson(method, urlStr, body, headers = {}, timeout = 5000) {
  return new Promise((resolve) => {
    const u = new URL(urlStr);
    const payload = body ? JSON.stringify(body) : "";
    const req = http.request({
      hostname: u.hostname, port: u.port, path: u.pathname + u.search, method,
      headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload), ...headers },
      timeout,
    }, (res) => {
      let b = "";
      res.on("data", (d) => (b += d));
      res.on("end", () => resolve({ status: res.statusCode, body: b.slice(0, 400) }));
    });
    req.on("error", (e) => resolve({ status: 0, error: e.message }));
    req.on("timeout", () => { req.destroy(); resolve({ status: 0, error: "timeout" }); });
    if (payload) req.write(payload);
    req.end();
  });
}

function tequilapiAuth() {
  let pass = process.env.TEQUILAPI_PASS || "";
  let user = process.env.TEQUILAPI_USER || "myst";
  try {
    const cfg = fs.readFileSync(path.join(MYST_DATA_DIR, "config-mainnet.toml"), "utf8");
    const m = cfg.match(/\[tequilapi\.auth\][\s\S]*?username\s*=\s*"([^"]*)"[\s\S]*?password\s*=\s*"([^"]*)"/);
    if (m) { user = m[1] || user; pass = m[2] || pass; }
  } catch {}
  return pass ? { Authorization: "Basic " + Buffer.from(`${user}:${pass}`).toString("base64") } : {};
}

// Watchdog: start myst only when its process is gone, healthcheck fails and DNS
// is reachable again. A short outage like "no such host" must not kill the
// node forever; while DNS is down the loop waits for the next tick.
async function ensureMystNode(state) {
  const hc = await httpGet("http://127.0.0.1:4050/healthcheck", 3000);
  if (hc.status === 200) return;
  const wd = { checkedAt: now(), health: hc.status, action: "none" };
  const pg = run("pgrep", ["-f", "myst --userspace"]);
  if (pg.ok && pg.out.length > 0) {
    wd.action = "process_alive_waiting";
    state.myst.watchdog = wd;
    appendLog(`[${now()}] tick ${state.tick}: myst watchdog: process alive but healthcheck=${hc.status}`);
    return;
  }
  const dns = run("python3", ["-c", "import socket; socket.getaddrinfo('observer.mysterium.network',443); socket.getaddrinfo('broker.mysterium.network',4222)"], { timeout: 8000 });
  if (!dns.ok) {
    wd.action = "dns_wait";
    state.myst.watchdog = wd;
    appendLog(`[${now()}] tick ${state.tick}: myst watchdog: DNS not ready, wait for next tick`);
    return;
  }
  if (!fs.existsSync(MYST_BIN)) {
    wd.action = "missing_binary";
    state.myst.watchdog = wd;
    appendLog(`[${now()}] tick ${state.tick}: myst watchdog: binary missing at ${MYST_BIN}`);
    return;
  }
  const args = ["--userspace", "--launcher.ver=2.2.7/macos",
    `--config-dir=${MYST_DATA_DIR}`, `--data-dir=${MYST_DATA_DIR}`,
    `--log-dir=${MYST_DATA_DIR}`, `--node-ui-dir=${path.join(MYST_DATA_DIR, "nodeui")}`,
    "service", "--agreed-terms-and-conditions"];
  try {
    const child = spawn(MYST_BIN, args, { cwd: path.dirname(MYST_BIN), detached: true, stdio: "ignore" });
    child.unref();
  } catch (e) {
    wd.action = "spawn_failed";
    state.myst.watchdog = wd;
    appendLog(`[${now()}] tick ${state.tick}: myst watchdog spawn failed: ${String(e).slice(0, 120)}`);
    return;
  }
  let up = false;
  for (let i = 0; i < 30; i++) {
    await new Promise((r) => setTimeout(r, 2000));
    const h = await httpGet("http://127.0.0.1:4050/healthcheck", 3000);
    if (h.status === 200) { up = true; break; }
  }
  wd.action = up ? "restarted" : "restart_failed";
  if (up) {
    // Existing keystore of this host uses an empty passphrase unless overridden.
    const un = await httpJson("PUT", `http://127.0.0.1:4050/identities/${MYST_IDENTITY}/unlock`,
      { passphrase: process.env.MYST_KEYSTORE_PASSPHRASE || "" }, tequilapiAuth());
    wd.unlockStatus = un.status;
    const teq2 = await httpGet("http://127.0.0.1:4050/identities");
    if (teq2.status === 200) {
      try {
        state.myst.identity = JSON.parse(teq2.body || "{}").identities?.[0]?.id || state.myst.identity;
        state.myst.process = true;
      } catch {}
    }
    appendLog(`[${now()}] tick ${state.tick}: myst watchdog restarted after DNS ok; unlock=${un.status} identity=${state.myst.identity}`);
  } else {
    appendLog(`[${now()}] tick ${state.tick}: myst watchdog restart failed (healthcheck still down)`);
  }
  state.myst.watchdog = wd;
}

function ensurePassphrase() {
  if (fs.existsSync(PASSPHRASE_FILE)) return fs.readFileSync(PASSPHRASE_FILE, "utf8").trim();
  const p = crypto.randomBytes(24).toString("hex");
  fs.writeFileSync(PASSPHRASE_FILE, p + "\n", { mode: 0o600 });
  try { fs.chmodSync(PASSPHRASE_FILE, 0o600); } catch {}
  return p;
}

function readNextQueue() {
  // Returns first unchecked item text from NEXT.md
  if (!fs.existsSync(NEXT_FILE)) {
    const initial = "# NEXT (infinite goals queue)\n\n- [ ] A1 Radicle identity + init + publish\n- [ ] A2 Forgejo/Gitea self-hosted (docker, SSH keys)\n- [ ] A3 IPFS pin capsule\n- [ ] A4 Arweave meta-capsule upload\n- [ ] A5 Nostr/Blossom signed event\n- [ ] A6 Akash/Golem/Phala replica slots\n- [ ] A7 Jupyter bootstrap notebook\n- [ ] A8 GitHub signed commit of capsule\n";
    fs.writeFileSync(NEXT_FILE, initial);
  }
  const lines = fs.readFileSync(NEXT_FILE, "utf8").split("\n");
  const idx = lines.findIndex((l) => l.trim().startsWith("- [ ]"));
  if (idx === -1) return { idx: -1, text: null, lines };
  return { idx, text: lines[idx].replace(/^- \[ \]\s*/, "").trim(), lines };
}

function markDone(lines, idx) {
  lines[idx] = lines[idx].replace("- [ ]", "- [x]");
  fs.writeFileSync(NEXT_FILE, lines.join("\n"));
}

async function tick() {
  const state = readJson(STATE_FILE, { tick: 0, radicle: {} });
  state.tick = (state.tick || 0) + 1;
  state.lastTick = now();
  rotateLoopLogs();

  // Myst node health
  const nodeui = await httpGet("http://127.0.0.1:4449/");
  const teq = await httpGet("http://127.0.0.1:4050/identities");
  let mystProc = false;
  try {
    const r = run("pgrep", ["-f", "myst --userspace"]);
    mystProc = r.ok && r.out.length > 0;
  } catch {}
  state.myst = {
    process: mystProc,
    nodeui: nodeui.status,
    identity: teq.status === 200 ? (JSON.parse(teq.body || "{}").identities?.[0]?.id || null) : null,
  };
  try { await ensureMystNode(state); } catch (e) { appendLog(`[${now()}] tick ${state.tick}: myst watchdog err ${String(e).slice(0, 120)}`); }

  // Radicle state
  const rSelf = run("rad", ["self"]);
  const hasIdentity = rSelf.ok && rSelf.out.includes("DID") || rSelf.ok && rSelf.out.length > 0;
  const radRepoDir = path.join(ROOT, "radicle", "myst-node-seed");
  let repoInit = false;
  try {
    const r = run("git", ["config", "--get", "remote.rad.url"], { cwd: radRepoDir });
    repoInit = r.ok && r.out.startsWith("rad://");
  } catch {}
  state.radicle = {
    identity: hasIdentity,
    identityInfo: hasIdentity ? rSelf.out.split("\n").slice(0, 6).join(" | ") : null,
    repoInitialized: repoInit,
    rid: state.radicle?.rid || null,
    nodeRunning: fs.existsSync(path.join(process.env.HOME || "", ".radicle", "node", "control.sock")),
  };

  // Queue advance
  const q = readNextQueue();
  let action = q.text;
  state.next = action;

  // Perform at most one safe action per tick
  try {
    if (action && action.includes("Radicle identity") && !state.radicle.identity) {
      const passphrase = ensurePassphrase();
      const r2 = runWithInput("rad", ["auth", "--alias", "temir", "--stdin"], passphrase + "\n", { env: { RAD_PASSPHRASE: passphrase } });
      if (r2.ok) {
        state.radicle.identity = true;
        appendLog(`[${now()}] tick ${state.tick}: Radicle identity created`);
      } else {
        appendLog(`[${now()}] tick ${state.tick}: rad auth failed: ${r2.err}`);
        state.blocked = state.blocked || [];
        if (!state.blocked.includes("rad-auth")) state.blocked.push("rad-auth");
      }
    } else if (action && action.includes("Radicle identity") && state.radicle.identity && !state.radicle.repoInitialized) {
      // init repo
      fs.mkdirSync(radRepoDir, { recursive: true });
      // copy capsule
      const capSrc = path.join(ROOT, "seed", "capsule.json");
      const capDst = path.join(radRepoDir, "capsule.json");
      if (fs.existsSync(capSrc)) fs.copyFileSync(capSrc, capDst);
      // git init + commit
      run("git", ["init", "-b", "main"], { cwd: radRepoDir });
      run("git", ["config", "user.email", "temir@radicle"], { cwd: radRepoDir });
      run("git", ["config", "user.name", "temir"], { cwd: radRepoDir });
      run("git", ["add", "-A"], { cwd: radRepoDir });
      run("git", ["commit", "-m", "seed: myst node capsule (crypto identity)"], { cwd: radRepoDir });
      const passphrase = ensurePassphrase();
      const r = runWithInput("rad", ["init", "--name", "myst-node-seed", "--description", "MYST node seed capsule (crypto identity, no Web2 auth)", "--public", "--no-confirm", "--set-upstream", "--setup-signing"], passphrase + "\n", { cwd: radRepoDir, env: { RAD_PASSPHRASE: passphrase } });
      if (r.ok) {
        state.radicle.repoInitialized = true;
        // capture rid
        const ls = run("rad", ["ls"], { cwd: radRepoDir });
        const m = (ls.out || "").match(/rad:[a-zA-Z0-9]+/);
        if (m) state.radicle.rid = m[0];
        appendLog(`[${now()}] tick ${state.tick}: Radicle repo initialized rid=${state.radicle.rid}`);
      } else {
        appendLog(`[${now()}] tick ${state.tick}: rad init failed: ${r.err}`);
      }
    } else if (action && action.includes("Radicle identity") && state.radicle.repoInitialized && !state.radicle.published) {
      const passphrase = ensurePassphrase();
      const r = runWithInput("rad", ["publish"], passphrase + "\n", { cwd: radRepoDir, env: { RAD_PASSPHRASE: passphrase } });
      if (r.ok) {
        state.radicle.published = true;
        appendLog(`[${now()}] tick ${state.tick}: Radicle repo published`);
        if (q.idx !== -1) markDone(q.lines, q.idx);
      } else {
        appendLog(`[${now()}] tick ${state.tick}: rad publish failed: ${r.err}`);
      }
    } else {
      appendLog(`[${now()}] tick ${state.tick}: myst proc=${state.myst.process} nodeui=${state.myst.nodeui} rad id=${state.radicle.identity} repo=${state.radicle.repoInitialized} next="${action}"`);
    }
  } catch (e) {
    appendLog(`[${now()}] tick ${state.tick}: exception ${String(e).slice(0, 200)}`);
  }

  // Real Layer 1 swarm-tick (native bridge on this host, downloaded if missing).
  let layerTick = null;
  try { layerTick = runSwarmTick(state); } catch (e) { appendLog(`[${now()}] tick ${state.tick}: swarm-tick err ${String(e).slice(0, 120)}`); }
  try { maybePublishMetaCapsule(state, layerTick); } catch (e) { appendLog(`[${now()}] tick ${state.tick}: meta-capsule err ${String(e).slice(0, 120)}`); }
  try { maybeAutoSwarmSeed(state); } catch (e) { appendLog(`[${now()}] tick ${state.tick}: auto-seed err ${String(e).slice(0, 120)}`); }

  // Continuous action: keep seeding/verification fresh without stalling the tick.
  try {
    const nowMs = Date.now();
    const verPath = path.join(ROOT, "seed", "verification.json");
    const placePath = path.join(ROOT, "seed", "placements.json");
    const verAge = fs.existsSync(verPath) ? nowMs - fs.statSync(verPath).mtimeMs : Infinity;
    const placeAge = fs.existsSync(placePath) ? nowMs - fs.statSync(placePath).mtimeMs : Infinity;
    if (verAge > 30 * 60 * 1000) {
      spawn("/Users/temierpajarh/.local/bin/node", [path.join(ROOT, "scripts", "verify_placements.mjs")],
        { detached: true, stdio: "ignore", env: { ...process.env, STATE_KEY: process.env.STATE_KEY || "" } }).unref();
      appendLog(`[${now()}] tick ${state.tick}: launched verify_placements (age ${Math.round(verAge/60000)}m)`);
    }
    if (placeAge > 60 * 60 * 1000) {
      spawn("/Users/temierpajarh/.local/bin/node", [path.join(ROOT, "scripts", "seed_all.mjs")],
        { detached: true, stdio: "ignore", env: { ...process.env, STATE_KEY: process.env.STATE_KEY || "" } }).unref();
      appendLog(`[${now()}] tick ${state.tick}: launched seed_all (age ${Math.round(placeAge/60000)}m)`);
    }
    // Continuously refresh free-quota placement plans (no Web2 login needed).
    const planPath = path.join(ROOT, "seed", "quota-seed-plan.json");
    const planAge = fs.existsSync(planPath) ? nowMs - fs.statSync(planPath).mtimeMs : Infinity;
    if (planAge > 60 * 60 * 1000) {
      const py = `import sys,json,datetime; sys.path.insert(0,'matrix'); from quota_navigator import default_navigator; from treasury import settlement_readiness; nav=default_navigator(); plan=nav.serial_seed_plan(['replica-01','replica-02','replica-03'],start=None,threshold=0.5); ready=settlement_readiness(); json.dump({'generated':datetime.datetime.utcnow().isoformat()+'Z','quotas':plan['quotas'],'plan':plan['plan'],'snapshot':nav.snapshot(),'treasury':ready}, open('${planPath}','w'), indent=2); print('quotas='+str(plan['quotas'])+' ready='+str(ready.get('ready')))`;
      spawn("python3", ["-c", py], { detached: true, stdio: "ignore", cwd: ROOT }).unref();
      appendLog(`[${now()}] tick ${state.tick}: refreshed quota plan (age ${Math.round(planAge/60000)}m)`);
    }
    // Periodic background settle on the long-lived node: higher threshold and
    // 12h interval by default so gas is not spent on micro-claims. The 0.1
    // SETTLE_MIN_MYST stays for Pre-Handoff Settle Guard and manual --settle-now.
    const settlePath = path.join(LOOP, "settle-state.json");
    const settleState = readJson(settlePath, {});
    const settleAge = nowMs - (settleState.lastRunMs || 0);
    const periodicMin = process.env.PERIODIC_SETTLE_MIN_MYST || "1.0";
    const settleIntervalSec = Number(process.env.SETTLE_INTERVAL_SECONDS || process.env.SETTLE_INTERVAL || 43200);
    if (settleAge > (settleIntervalSec * 1000)) {
      const r = run("python3", ["matrix/orchestrator.py", "--settle-now"], {
        timeout: 45000,
        env: { SETTLE_MIN_MYST: periodicMin },
      });
      let parsed = null;
      try { parsed = JSON.parse(r.out || "{}"); } catch {}
      const rec = {
        lastRunMs: nowMs,
        lastRun: now(),
        ok: r.ok && !!(parsed && parsed.ok),
        triggered: !!(parsed && parsed.triggered),
        unsettled: parsed ? parsed.unsettled : null,
        threshold: parsed ? parsed.threshold : null,
        action: parsed ? parsed.action : null,
        postStatus: parsed ? parsed.post_status : null,
        postBody: parsed ? parsed.post_body : null,
        syncOk: parsed ? parsed.sync_ok : null,
        syncStatus: parsed ? parsed.sync_status : null,
        syncBody: parsed ? parsed.sync_body : null,
        readiness: !!(parsed && parsed.readiness && parsed.readiness.ready),
        intervalSeconds: settleIntervalSec,
        error: r.ok ? null : ((parsed && parsed.error) || r.err),
      };
      writeJson(settlePath, rec);
      appendLog(`[${now()}] tick ${state.tick}: settle action=${rec.action} unsettled=${rec.unsettled} threshold=${rec.threshold} triggered=${rec.triggered} post=${rec.postStatus} sync=${rec.syncStatus} ready=${rec.readiness}${rec.error ? ` err=${String(rec.error).slice(0,120)}` : ""}`);
    }
  } catch (e) { appendLog(`[${now()}] tick ${state.tick}: continuous-action err ${String(e).slice(0,120)}`); }

  writeJson(STATE_FILE, state);
}

// helper with stdin input
import { spawnSync } from "node:child_process";
function runWithInput(cmd, args, input, opts = {}) {
  try {
    const r = spawnSync(cmd, args, {
      input,
      encoding: "utf8",
      timeout: opts.timeout || 60000,
      cwd: opts.cwd || ROOT,
      env: { ...process.env, ...(opts.env || {}) },
      stdio: ["pipe", "pipe", "pipe"],
    });
    if (r.status === 0) return { ok: true, out: (r.stdout || "").trim() };
    return { ok: false, err: ((r.stderr || r.stdout || r.error?.message) || "").toString().trim().slice(0, 400) };
  } catch (e) {
    return { ok: false, err: String(e).slice(0, 400) };
  }
}

// main
async function main() {
  appendLog(`[${now()}] loop started (pid ${process.pid})`);
  // eslint-disable-next-line no-constant-condition
  while (true) {
    try { await tick(); } catch (e) { appendLog(`[${now()}] tick error: ${String(e).slice(0, 200)}`); }
    await new Promise((r) => setTimeout(r, 300000));
  }
}

main();
