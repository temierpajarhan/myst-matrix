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

fs.mkdirSync(LOOP, { recursive: true });

function now() { return new Date().toISOString(); }

function readJson(p, fallback) {
  try { return JSON.parse(fs.readFileSync(p, "utf8")); } catch { return fallback; }
}

function writeJson(p, v) {
  fs.writeFileSync(p, JSON.stringify(v, null, 2) + "\n");
}

function appendLog(line) {
  fs.appendFileSync(ACTIVITY, line + "\n");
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
    return { ok: false, err: (e && (e.stderr || e.message) || "").toString().trim().slice(0, 300) };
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
    // Periodic / forced TequilAPI claim of unsettled MYST (>= SETTLE_MIN_MYST, default 0.1).
    const settlePath = path.join(LOOP, "settle-state.json");
    const settleState = readJson(settlePath, {});
    const settleAge = nowMs - (settleState.lastRunMs || 0);
    if (settleAge > (Number(process.env.SETTLE_INTERVAL_SECONDS || 900) * 1000)) {
      const r = run("python3", ["matrix/orchestrator.py", "--settle-now"], {
        timeout: 30000,
        env: { SETTLE_MIN_MYST: process.env.SETTLE_MIN_MYST || "0.1" },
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
        readiness: !!(parsed && parsed.readiness && parsed.readiness.ready),
        error: r.ok ? null : r.err,
      };
      writeJson(settlePath, rec);
      appendLog(`[${now()}] tick ${state.tick}: settle action=${rec.action} unsettled=${rec.unsettled} threshold=${rec.threshold} triggered=${rec.triggered} ready=${rec.readiness}${rec.error ? ` err=${rec.error.slice(0,120)}` : ""}`);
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
