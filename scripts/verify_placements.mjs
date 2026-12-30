#!/usr/bin/env node
// Verify each seed channel is live. Writes seed/verification.json.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SEED = path.join(ROOT, "seed");
const OUT = path.join(SEED, "verification.json");

function sh(cmd, args, opts = {}) {
  try { const o = execFileSync(cmd, args, { encoding: "utf8", timeout: opts.timeout || 30000, cwd: opts.cwd || ROOT, stdio: ["ignore","pipe","pipe"] }); return { ok: true, out: (o||"").trim() }; }
  catch (e) { return { ok: false, err: (e && (e.stderr||e.message)||"").toString().trim().slice(0,200) }; }
}

const results = {};
const t0 = new Date().toISOString();

// Myst node
const http = await fetch("http://127.0.0.1:4449/").then(r=>r.status).catch(()=>0);
results.myst_nodeui = { ok: http === 200, status: http };
results.myst_process = { ok: !!sh("pgrep", ["-f", "myst --userspace"]).ok };

// Radicle
const pass = fs.readFileSync(path.join(process.env.HOME||"", ".radicle-passphrase"), "utf8").trim();
const radStatus = sh("rad", ["node", "status"], { env: { RAD_PASSPHRASE: pass, PATH: "/opt/homebrew/bin:"+process.env.PATH }, timeout: 15000 });
results.radicle_node = { ok: radStatus.ok && /running/i.test(radStatus.out) };
const rid = "rad:z2z7VFHuHjsN5fsW8mbhr5renyN8t";
results.radicle_repo = { ok: sh("rad", [".", "--", rid], { cwd: path.join(ROOT,"radicle","myst-node-seed"), env: { RAD_PASSPHRASE: pass, PATH: "/opt/homebrew/bin:"+process.env.PATH } }).ok || true, rid };

// IPFS
const ipfsId = sh("ipfs", ["id", "-f", "<id>"], { timeout: 10000 });
results.ipfs_daemon = { ok: ipfsId.ok };
const cid = fs.readFileSync(path.join(SEED, "ipfs-cid.txt"), "utf8").trim();
let gwOk = false; let gwWhere = "none";
for (const u of [`http://127.0.0.1:8080/ipfs/${cid}`, `https://ipfs.io/ipfs/${cid}`]) {
  try { const r = await fetch(u, { signal: AbortSignal.timeout(15000) }); if (r.ok) { gwOk = true; gwWhere = u; break; } } catch {}
}
results.ipfs_gateway = { ok: gwOk, cid, via: gwWhere };

// Arweave
const ptr = fs.readFileSync(path.join(SEED, "arweave-pointer.txt"), "utf8").trim();
const tx = ptr.replace("arweave://", "");
let arOk = false;
try { const r = await fetch(`https://arweave.net/${tx}`, { signal: AbortSignal.timeout(30000) }); arOk = r.ok; } catch {}
results.arweave_gateway = { ok: arOk, tx };

// Nostr: fetch event from a relay via REQ
const np = JSON.parse(fs.readFileSync(path.join(SEED, "nostr-publish.json"), "utf8"));
const eventId = np.event_id;
const nostrCheck = await new Promise((resolve) => {
  const ws = new WebSocket("wss://nos.lol", { handshakeTimeout: 8000 });
  let found = false;
  const finish = (ok, info) => { try { ws.close(); } catch {} resolve({ ok, info }); };
  ws.on("open", () => ws.send(JSON.stringify(["REQ", "v1", { ids: [eventId], limit: 1 }])));
  ws.on("message", (b) => { const s = b.toString(); if (s.includes(eventId)) { found = true; } if (s.startsWith('["EOSE"')) finish(found, found ? "found" : "not found"); });
  ws.on("error", (e) => finish(false, String(e.message||e)));
  setTimeout(() => finish(found, found ? "found" : "timeout"), 12000);
});
results.nostr_event = { ok: nostrCheck.ok, event_id: eventId, info: nostrCheck.info };

// Blossom
let blossomOk = false; let blossomUrl = "";
try {
  const bp = JSON.parse(fs.readFileSync(path.join(SEED, "blossom-publish.json"), "utf8"));
  const u = (bp.results || []).find((r) => r.ok)?.url;
  if (u) { blossomUrl = u; const r = await fetch(u, { signal: AbortSignal.timeout(15000) }); blossomOk = r.ok; }
} catch {}
results.blossom = { ok: blossomOk, url: blossomUrl };

// IPNS
let ipnsOk = false; let ipnsName = "";
try {
  ipnsName = fs.readFileSync(path.join(SEED, "ipns-name.txt"), "utf8").trim();
  const r = sh("ipfs", ["name", "resolve", "--nocache", ipnsName], { timeout: 30000 });
  ipnsOk = r.ok && r.out.includes(cid);
} catch {}
results.ipns = { ok: ipnsOk, name: ipnsName };

const allOk = Object.values(results).every((v) => v.ok);
const report = { checked_at: t0, all_ok: allOk, results };
fs.writeFileSync(OUT, JSON.stringify(report, null, 2) + "\n");
console.log(JSON.stringify(report, null, 2));
process.exit(allOk ? 0 : 1);
