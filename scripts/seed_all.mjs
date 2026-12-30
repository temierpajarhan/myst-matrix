#!/usr/bin/env node
// Continuous replicator: seed the non-secret node capsule to every available
// crypto-native channel. Idempotent; logs placements to seed/placements.json.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";
import WebSocket from "ws";
import { schnorr } from "@noble/curves/secp256k1";
import { sha256 } from "@noble/hashes/sha256";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SEED = path.join(ROOT, "seed");
const CAPSULE = path.join(SEED, "capsule.json");
const PLACE = path.join(SEED, "placements.json");
const RELAYS = ["wss://nos.lol", "wss://relay.primal.net", "wss://relay.damus.io", "wss://relay.snort.social", "wss://offchain.pub", "wss://nostr.mom", "wss://relay.nostr.net", "wss://nostr.oxtr.dev", "wss://relay.nostr.info"];

function sh(cmd, args, opts = {}) {
  try {
    const out = execFileSync(cmd, args, { encoding: "utf8", timeout: opts.timeout || 60000, cwd: opts.cwd || ROOT, env: { ...process.env, ...(opts.env || {}) }, stdio: ["ignore", "pipe", "pipe"] });
    return { ok: true, out: (out || "").trim() };
  } catch (e) {
    return { ok: false, err: (e && (e.stderr || e.message) || "").toString().trim().slice(0, 300) };
  }
}

function loadStateKey() {
  if (process.env.STATE_KEY) return process.env.STATE_KEY.trim();
  const ef = path.join(process.env.HOME || "", ".env");
  if (fs.existsSync(ef)) { const m = fs.readFileSync(ef, "utf8").match(/^STATE_KEY=(.+)$/m); if (m) return m[1].trim(); }
  throw new Error("STATE_KEY missing");
}

const capsule = JSON.parse(fs.readFileSync(CAPSULE, "utf8"));
const placements = fs.existsSync(PLACE) ? JSON.parse(fs.readFileSync(PLACE, "utf8")) : {};
placements.updated = new Date().toISOString();
placements.capsule_sha256 = crypto.createHash("sha256").update(fs.readFileSync(CAPSULE)).digest("hex");

// 1. IPFS
const ipfs = sh("ipfs", ["add", "-q", "--cid-version", "1", CAPSULE], { timeout: 30000 });
if (ipfs.ok) {
  const cid = ipfs.out.split("\n").pop().trim();
  placements.ipfs = { cid, url: `ipfs://${cid}`, gateway: `https://ipfs.io/ipfs/${cid}`, at: new Date().toISOString() };
  fs.writeFileSync(path.join(SEED, "ipfs-cid.txt"), cid + "\n");
  console.log("IPFS:", cid);

// 1b. IPNS (mutable pointer to capsule CID, crypto identity)
try {
  const ipns = sh("ipfs", ["name", "publish", "--key=self", `--quieter`, `/ipfs/${cid}`], { timeout: 120000 });
  const name = sh("ipfs", ["id", "-f", "<id>"], { timeout: 10000 });
  const ipnsName = name.ok ? `/ipns/${name.out}` : "";
  if (ipnsName) fs.writeFileSync(path.join(SEED, "ipns-name.txt"), ipnsName + "\n");
  placements.ipns = { ok: !!ipnsName, name: ipnsName, cid, at: new Date().toISOString() };
  console.log("IPNS:", ipnsName || "FAILED");
} catch (e) { placements.ipns = { ok: false, error: String(e.message||e).slice(0,200) }; console.log("IPNS: error", String(e.message||e).slice(0,120)); }
} else {
  placements.ipfs = { error: ipfs.err, at: new Date().toISOString() };
  console.log("IPFS FAIL:", ipfs.err);
}

// 2. Nostr
const stateKey = loadStateKey();
const sk = crypto.createHmac("sha256", stateKey).update("nostr:myst-node-seed").digest();
const pk = Buffer.from(schnorr.getPublicKey(sk)).toString("hex");
const content = JSON.stringify(capsule);
const created_at = Math.floor(Date.now() / 1000);
const tags = [["t", "myst"], ["t", "mystnodes"], ["t", "depin"], ["t", "seed-capsule"]];
const ev = { kind: 30078, pubkey: pk, created_at, tags, content };
const serialized = JSON.stringify([0, ev.pubkey, ev.created_at, ev.kind, ev.tags, ev.content]);
const id = crypto.createHash("sha256").update(serialized).digest("hex");
const sig = Buffer.from(schnorr.sign(id, sk)).toString("hex");
const signed = { ...ev, id, sig };
const nostrResults = [];
for (const relay of RELAYS) {
  const r = await new Promise((resolve) => {
    let done = false; const ws = new WebSocket(relay, { handshakeTimeout: 8000 });
    const finish = (ok, info) => { if (done) return; done = true; try { ws.close(); } catch {} resolve({ relay, ok, info }); };
    ws.on("open", () => ws.send(JSON.stringify(["EVENT", signed])));
    ws.on("message", (b) => { const s = b.toString(); if (s.startsWith('["OK"')) finish(true, s.slice(0, 120)); });
    ws.on("error", (e) => finish(false, String(e.message || e)));
    ws.on("close", () => finish(false, "closed"));
    setTimeout(() => finish(false, "timeout"), 10000);
  });
  nostrResults.push(r);
  console.log(r.ok ? "NOSTR OK " : "NOSTR FAIL", relay, r.info);
}
placements.nostr = { pubkey: pk, event_id: id, created_at, relays: nostrResults, at: new Date().toISOString() };
fs.writeFileSync(path.join(SEED, "nostr-publish.json"), JSON.stringify(placements.nostr, null, 2) + "\n");


// 2b. Blossom (crypto-native media server, Nostr auth)
try {
  const blossom = await (async () => {
    const { execFileSync } = await import("node:child_process");
    // reuse blossom script logic inline is heavy; instead call the dedicated script
    return null;
  })();
} catch (e) {}
// Run blossom seeder as subprocess
const blossomRes = sh("node", ["scripts/blossom_seed_capsule.mjs"], { env: { STATE_KEY: loadStateKey() }, timeout: 60000 });
placements.blossom = { ok: blossomRes.ok, info: blossomRes.ok ? "uploaded" : blossomRes.err, at: new Date().toISOString() };
console.log("BLOSSOM:", blossomRes.ok ? "ok" : blossomRes.err);

// 3. Radicle push (if changed)
const radRepo = path.join(ROOT, "radicle", "myst-node-seed");
const pass = fs.readFileSync(path.join(process.env.HOME || "", ".radicle-passphrase"), "utf8").trim();
// update capsule copy in rad repo
fs.copyFileSync(CAPSULE, path.join(radRepo, "capsule.json"));
// write placements copy too
fs.writeFileSync(path.join(radRepo, "placements.json"), JSON.stringify(placements, null, 2) + "\n");
const gitStatus = sh("git", ["status", "--porcelain"], { cwd: radRepo });
if (gitStatus.ok && gitStatus.out.length > 0) {
  sh("git", ["add", "-A"], { cwd: radRepo });
  sh("git", ["commit", "-m", `seed: update capsule placements ${new Date().toISOString()}`], { cwd: radRepo, env: { GIT_AUTHOR_NAME: "temir", GIT_AUTHOR_EMAIL: "temir@radicle", GIT_COMMITTER_NAME: "temir", GIT_COMMITTER_EMAIL: "temir@radicle" } });
  const push = sh("git", ["push", "rad", "main"], { cwd: radRepo, env: { RAD_PASSPHRASE: pass }, timeout: 120000 });
  placements.radicle = { rid: "rad:z2z7VFHuHjsN5fsW8mbhr5renyN8t", pushed: push.ok, info: push.ok ? "pushed" : push.err, at: new Date().toISOString() };
  console.log("RADICLE push:", push.ok ? "ok" : push.err);
} else {
  placements.radicle = { rid: "rad:z2z7VFHuHjsN5fsW8mbhr5renyN8t", pushed: false, info: "no changes", at: new Date().toISOString() };
  console.log("RADICLE: no changes");
}

// 4. Arweave (only if capsule hash changed since last upload)
const hashFile = path.join(SEED, "capsule.sha256");
const lastHash = fs.existsSync(hashFile) ? fs.readFileSync(hashFile, "utf8").trim() : "";
const curHash = placements.capsule_sha256;
let arweavePointer = fs.existsSync(path.join(SEED, "arweave-pointer.txt")) ? fs.readFileSync(path.join(SEED, "arweave-pointer.txt"), "utf8").trim() : "";
if (curHash !== lastHash || !arweavePointer) {
  const arKey = (function () {
    // derive via nodecfg logic inline
    const crypto2 = crypto;
    const STATE_KEY = loadStateKey();
    const nodeId = crypto2.createHash("sha256").update(STATE_KEY).digest("hex").slice(0, 16);
    return crypto2.createHmac("sha256", STATE_KEY).update(`arweave:${nodeId}`).digest("hex");
  })();
  const r = sh("python3", ["matrix/storage.py", "push", CAPSULE, "arweave://"], { env: { ARWEAVE_ED25519_KEY: arKey, STATE_KEY: loadStateKey() }, timeout: 120000 });
  if (r.ok) {
    arweavePointer = r.out.trim();
    fs.writeFileSync(path.join(SEED, "arweave-pointer.txt"), arweavePointer + "\n");
    fs.writeFileSync(hashFile, curHash + "\n");
    placements.arweave = { pointer: arweavePointer, uploaded: true, at: new Date().toISOString() };
    console.log("ARWEAVE:", arweavePointer);
  } else {
    placements.arweave = { pointer: arweavePointer, uploaded: false, error: r.err, at: new Date().toISOString() };
    console.log("ARWEAVE FAIL:", r.err);
  }
} else {
  placements.arweave = { pointer: arweavePointer, uploaded: false, info: "unchanged, skipped", at: new Date().toISOString() };
  console.log("ARWEAVE: unchanged, skipped");
}

fs.writeFileSync(PLACE, JSON.stringify(placements, null, 2) + "\n");
console.log("PLACEMENTS written:", PLACE);
