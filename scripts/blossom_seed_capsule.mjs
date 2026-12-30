#!/usr/bin/env node
// Upload the non-secret node capsule to Blossom media servers using Nostr key auth (BIP340).
// Blossom spec: PUT /upload with Authorization: Nostr <base64(JSON event kind 24242)>.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { schnorr } from "@noble/curves/secp256k1";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CAPSULE = path.join(ROOT, "seed", "capsule.json");
const OUT = path.join(ROOT, "seed", "blossom-publish.json");
const SERVERS = ["https://blossom.primal.net", "https://blossom.oxtr.dev", "https://blossom.f7z.io", "https://blossom.nostr.build", "https://blossom.band", "https://cdn.satellite.earth"];

function loadStateKey() {
  if (process.env.STATE_KEY) return process.env.STATE_KEY.trim();
  const ef = path.join(process.env.HOME || "", ".env");
  if (fs.existsSync(ef)) { const m = fs.readFileSync(ef, "utf8").match(/^STATE_KEY=(.+)$/m); if (m) return m[1].trim(); }
  throw new Error("STATE_KEY missing");
}

const data = fs.readFileSync(CAPSULE);
const sha = crypto.createHash("sha256").update(data).digest("hex");
const stateKey = loadStateKey();
const sk = crypto.createHmac("sha256", stateKey).update("nostr:myst-node-seed").digest();
const pk = Buffer.from(schnorr.getPublicKey(sk)).toString("hex");

const auth = {
  kind: 24242,
  created_at: Math.floor(Date.now() / 1000),
  tags: [["t", "upload"], ["x", sha], ["expiration", String(Math.floor(Date.now() / 1000) + 3600)], ["name", "myst-node-capsule.json"]],
  content: `Upload myst node capsule ${sha.slice(0, 16)}`,
  pubkey: pk,
};
const ser = JSON.stringify([0, auth.pubkey, auth.created_at, auth.kind, auth.tags, auth.content]);
auth.id = crypto.createHash("sha256").update(ser).digest("hex");
auth.sig = Buffer.from(schnorr.sign(auth.id, sk)).toString("hex");
const header = "Nostr " + Buffer.from(JSON.stringify(auth)).toString("base64");

const results = [];
for (const server of SERVERS) {
  try {
    const res = await fetch(server + "/upload", {
      method: "PUT",
      headers: { Authorization: header, "Content-Type": "application/json", "X-SHA-256": sha },
      body: data,
      signal: AbortSignal.timeout(20000),
    });
    const text = (await res.text()).slice(0, 300);
    let url = "";
    try { const j = JSON.parse(text); url = j.url || ""; } catch {}
    results.push({ server, ok: res.ok, status: res.status, url, body: text });
    console.log(res.ok ? "BLOSSOM OK" : "BLOSSOM FAIL", server, res.status, url || text.slice(0, 120));
  } catch (e) {
    results.push({ server, ok: false, error: String(e.message || e).slice(0, 200) });
    console.log("BLOSSOM ERR", server, String(e.message || e).slice(0, 120));
  }
}
fs.writeFileSync(OUT, JSON.stringify({ pubkey: pk, sha256: sha, created_at: auth.created_at, results }, null, 2) + "\n");
process.exit(results.some(r => r.ok) ? 0 : 1);
