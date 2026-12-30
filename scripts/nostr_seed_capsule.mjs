#!/usr/bin/env node
// Publish the non-secret node capsule to Nostr relays with a key derived from STATE_KEY.
// Identity = Nostr pubkey (secp256k1 / BIP340). No Web2 account, no email.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { schnorr } from "@noble/curves/secp256k1";
import { sha256 } from "@noble/hashes/sha256";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CAPSULE = process.argv[2] || path.join(ROOT, "seed", "capsule.json");
const RELAYS = (process.argv[3] || "wss://relay.damus.io,wss://nos.lol,wss://relay.primal.net").split(",");

function loadStateKey() {
  if (process.env.STATE_KEY) return process.env.STATE_KEY.trim();
  const envFile = path.join(process.env.HOME || "", ".env");
  if (fs.existsSync(envFile)) {
    const m = fs.readFileSync(envFile, "utf8").match(/^STATE_KEY=(.+)$/m);
    if (m) return m[1].trim();
  }
  throw new Error("STATE_KEY not found");
}

const hex = (b) => Buffer.from(b).toString("hex");
const stateKey = loadStateKey();
// Nostr secret key = first 32 bytes of HMAC-SHA256(STATE_KEY, "nostr:<node>")
const sk = crypto.createHmac("sha256", stateKey).update("nostr:myst-node-seed").digest();
const pk = hex(schnorr.getPublicKey(sk));

const capsule = JSON.parse(fs.readFileSync(CAPSULE, "utf8"));
const content = JSON.stringify(capsule);
const created_at = Math.floor(Date.now() / 1000);
const tags = [["t", "myst"], ["t", "mystnodes"], ["t", "depin"], ["t", "seed-capsule"], ["L", "myst-node"]];
const event = { kind: 30078, pubkey: pk, created_at, tags, content };
const serialized = JSON.stringify([0, event.pubkey, event.created_at, event.kind, event.tags, event.content]);
const id = hex(sha256(new TextEncoder().encode(serialized)));
const sig = hex(schnorr.sign(id, sk));
const signed = { ...event, id, sig };

console.log("nostr pubkey:", pk);
console.log("event id:", id);

function publish(relay) {
  return new Promise((resolve) => {
    let done = false;
    const ws = new WebSocket(relay, { handshakeTimeout: 8000 });
    const finish = (ok, info) => { if (done) return; done = true; try { ws.close(); } catch {} resolve({ relay, ok, info }); };
    ws.on("open", () => ws.send(JSON.stringify(["EVENT", signed])));
    ws.on("message", (buf) => {
      const s = buf.toString();
      if (s.startsWith('["OK"')) finish(true, s.slice(0, 160));
    });
    ws.on("error", (e) => finish(false, String(e.message || e)));
    ws.on("close", () => finish(false, "closed"));
    setTimeout(() => finish(false, "timeout"), 10000);
  });
}

const results = await Promise.all(RELAYS.map(publish));
for (const r of results) console.log(r.ok ? "OK " : "FAIL", r.relay, r.info);
const out = { pubkey: pk, event_id: id, created_at, relays: results };
fs.writeFileSync(path.join(ROOT, "seed", "nostr-publish.json"), JSON.stringify(out, null, 2) + "\n");
process.exit(results.some((r) => r.ok) ? 0 : 1);
