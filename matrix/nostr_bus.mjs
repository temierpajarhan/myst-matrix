#!/usr/bin/env node
// Nostr bus for the matrix contours: publish and read kind:30078 events over
// live relays. Key = HKDF-SHA256(STATE_KEY, salt="matrix", info="nostr:v1"),
// BIP340 Schnorr on BigInt, no external dependencies (Node 22 WebSocket).
//
//   nostr_bus.mjs pub  --d <dtag> --content <text|@file> [--kind 30078]
//                      [--tag k=v ...] [--relay wss://...]
//   nostr_bus.mjs wait --d <dtag> [--where key=value] [--timeout 90]
//                      [--out file] [--relay wss://...]
import fs from 'node:fs';
import crypto from 'node:crypto';

const P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2Fn;
const N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141n;
const Gx = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798n;
const Gy = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8n;
const MOD = (a, m = P) => ((a % m) + m) % m;
const INV = (a, m = P) => {
  let [t, nt, r, nr] = [0n, 1n, m, MOD(a, m)];
  while (nr) { const q = r / nr; [t, nt] = [nt, t - q * nt]; [r, nr] = [nr, r - q * nr]; }
  if (r !== 1n) throw new Error('no inverse');
  return MOD(t, m);
};
function add(p, q) {
  if (!p) return q; if (!q) return p;
  if (p[0] === q[0]) {
    if (MOD(p[1] + q[1]) === 0n) return null;
    const l = MOD(3n * p[0] * p[0] * INV(2n * p[1]));
    const x = MOD(l * l - 2n * p[0]);
    return [x, MOD(l * (p[0] - x) - p[1])];
  }
  const l = MOD((q[1] - p[1]) * INV(q[0] - p[0]));
  const x = MOD(l * l - p[0] - q[0]);
  return [x, MOD(l * (p[0] - x) - p[1])];
}
function mul(k, p = [Gx, Gy]) {
  let r = null; k = MOD(k, N);
  while (k > 0n) { if (k & 1n) r = add(r, p); p = add(p, p); k >>= 1n; }
  return r;
}
function powm(b, e, m) { let r = 1n; b = MOD(b, m); while (e > 0n) { if (e & 1n) r = r * b % m; b = b * b % m; e >>= 1n; } return r; }
function liftX(x) {
  const c = MOD(x * x * x + 7n);
  let y = powm(c, (P + 1n) / 4n, P);
  if (MOD(y * y) !== c) throw new Error('no sqrt');
  if (y & 1n) y = P - y;
  return [x, y];
}
const sha256 = (d) => crypto.createHash('sha256').update(d).digest();
const tagHash = (tag, m) => { const t = sha256(Buffer.from(tag)); return sha256(Buffer.concat([t, t, m])); };
const b32 = (n) => Buffer.from(n.toString(16).padStart(64, '0'), 'hex');

function sign(msg32, d) {
  const [px, py] = mul(d);
  const dd = (py & 1n) ? N - d : d;
  const aux = crypto.randomBytes(32);
  const k0 = BigInt('0x' + tagHash('BIP0340/nonce', Buffer.concat([b32(dd), b32(px), msg32, aux])).toString('hex')) % N;
  if (k0 === 0n) throw new Error('nonce zero');
  const R = mul(k0); const rx = R[0];
  const k = (R[1] & 1n) ? N - k0 : k0;
  const e = BigInt('0x' + tagHash('BIP0340/challenge', Buffer.concat([b32(rx), b32(px), msg32])).toString('hex')) % N;
  const s = MOD(k + e * dd, N);
  return Buffer.concat([b32(rx), b32(s)]).toString('hex');
}

function verify(pxHex, msg32, sigHex) {
  try {
    if (sigHex.length !== 128 || pxHex.length !== 64) return false;
    const px = BigInt('0x' + pxHex);
    const r = BigInt('0x' + sigHex.slice(0, 64));
    const s = BigInt('0x' + sigHex.slice(64));
    if (px >= P || r >= P || s >= N) return false;
    const e = BigInt('0x' + tagHash('BIP0340/challenge', Buffer.concat([b32(r), b32(px), msg32])).toString('hex')) % N;
    const Ppt = liftX(px);
    const R = add(mul(s), mul(N - e, Ppt));
    if (!R) return false;
    if (R[1] & 1n) return false;
    return R[0] === r;
  } catch { return false; }
}

// Ed25519 verification for SubjectPassport (Node crypto, no deps).
const ED25519_SPKI = Buffer.from('302a300506032b6570032100', 'hex');
function verifyEd25519(pubHex, msg, sigHex) {
  try {
    if (!/^[0-9a-fA-F]{64}$/.test(pubHex) || !/^[0-9a-fA-F]{128}$/.test(sigHex)) return false;
    const key = crypto.createPublicKey({ key: Buffer.concat([ED25519_SPKI, Buffer.from(pubHex, 'hex')]), format: 'der', type: 'spki' });
    return crypto.verify(null, Buffer.from(msg), key, Buffer.from(sigHex, 'hex'));
  } catch { return false; }
}
function actCanonical(a) {
  const at = Buffer.alloc(8); at.writeBigUInt64BE(BigInt(a.at || 0));
  return Buffer.concat([
    Buffer.from('layer1/act/v1|'), Buffer.from(String(a.kind || '')), Buffer.from('|'),
    Buffer.from(String(a.subject_id || '')), Buffer.from('|'), at,
    Buffer.from(String(a.payload_hash || ''), 'hex'),
  ]);
}
function passportCanonical(doc) {
  const gen = Buffer.alloc(8); gen.writeBigUInt64BE(BigInt(doc.gen || 0));
  const hexBuf = (s) => Buffer.from(String(s || ''), 'hex');
  const sp = doc.subject_pubkey || {};
  const parts = [
    Buffer.from('layer1/subject-passport/v1|'), Buffer.from(String(doc.subject_id || '')), Buffer.from('|'),
    hexBuf(sp.iroh_ed25519), Buffer.from('|'),
    Buffer.from(String(sp.nostr_secp256k1 || '')), Buffer.from('|'),
    Buffer.from(String(sp.biscuit_root || '')), Buffer.from('|'),
    hexBuf(doc.pcd_digest), Buffer.from('|'), gen, Buffer.from('|'),
    Buffer.from(String(doc.ergonomic_profile || '')),
  ];
  for (const texture of (doc.active_textures || [])) { parts.push(Buffer.from('|'), Buffer.from(String(texture))); }
  for (const act of (doc.live_acts || [])) { parts.push(Buffer.from(';'), actCanonical(act)); }
  return Buffer.concat(parts);
}
function verifyPassport(doc) {
  try {
    if (!doc || doc.schema !== 'subject-passport/v1') return false;
    const pub = String(doc.signing_pubkey || '');
    if (!verifyEd25519(pub, passportCanonical(doc), String(doc.signature || ''))) return false;
    for (const act of (doc.live_acts || [])) {
      if (!verifyEd25519(pub, actCanonical(act), String(act.signature || ''))) return false;
    }
    return true;
  } catch { return false; }
}

function identity() {
  const sk = process.env.STATE_KEY;
  if (!sk) throw new Error('STATE_KEY missing');
  const key = Buffer.from(crypto.hkdfSync('sha256', Buffer.from(sk, 'utf8'),
    Buffer.from('matrix'), Buffer.from('nostr:v1'), 32));
  const d = MOD(BigInt('0x' + key.toString('hex')), N);
  return { d, pubkey: b32(mul(d)[0]).toString('hex') };
}

function eventId(ev) {
  return sha256(Buffer.from(JSON.stringify([0, ev.pubkey, ev.created_at, ev.kind, ev.tags, ev.content]), 'utf8'));
}
function signEvent(id, kind, created_at, tags, content) {
  const ev = { kind, pubkey: id.pubkey, created_at, tags, content };
  const idBuf = eventId(ev);
  ev.id = idBuf.toString('hex');
  ev.sig = sign(idBuf, id.d);
  return ev;
}
function checkEvent(ev) {
  if (!ev || typeof ev.content !== 'string' || !ev.pubkey || !ev.sig) return false;
  const idBuf = eventId(ev);
  if (idBuf.toString('hex') !== ev.id) return false;
  return verify(ev.pubkey, idBuf, ev.sig);
}

const DEFAULT_RELAYS = ['wss://nos.lol', 'wss://relay.primal.net', 'wss://offchain.pub', 'wss://relay.damus.io'];
function parseArgs(argv) {
  const out = { _: [], tags: [], relays: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--tag') out.tags.push(argv[++i]);
    else if (a === '--relay') out.relays.push(argv[++i]);
    else if (a.startsWith('--')) out[a.slice(2)] = argv[++i];
    else out._.push(a);
  }
  if (!out.relays.length) out.relays = DEFAULT_RELAYS.slice();
  return out;
}

async function publish(args) {
  const id = identity();
  let content = args.content ?? '';
  if (content.startsWith('@')) content = fs.readFileSync(content.slice(1), 'utf8');
  const tags = [['d', args.d]];
  for (const kv of args.tags) { const p = kv.indexOf('='); tags.push([kv.slice(0, p), kv.slice(p + 1)]); }
  const ev = signEvent(id, Number(args.kind || 30078), Math.floor(Date.now() / 1000), tags, content);
  const results = [];
  await Promise.all(args.relays.map((url) => new Promise((resolve) => {
    let done = false; let ws;
    const finish = (ok, info) => {
      if (done) return; done = true;
      results.push({ relay: url, ok, info });
      try { ws.close(); } catch {}
      resolve();
    };
    try { ws = new WebSocket(url); } catch (e) { return finish(false, String(e)); }
    const timer = setTimeout(() => finish(false, 'timeout'), 15000);
    ws.onopen = () => ws.send(JSON.stringify(['EVENT', ev]));
    ws.onmessage = (m) => {
      try {
        const a = JSON.parse(m.data);
        if (a[0] === 'OK' && a[1] === ev.id) { clearTimeout(timer); finish(!!a[2], String(a[3] || '')); }
      } catch {}
    };
    ws.onerror = () => { clearTimeout(timer); finish(false, 'ws error'); };
    ws.onclose = () => { clearTimeout(timer); if (!done) finish(false, 'closed'); };
  })));
  const ok = results.some((r) => r.ok);
  console.log('NOSTR_PUB ' + JSON.stringify({ ok, id: ev.id, pubkey: ev.pubkey, d: args.d, created_at: ev.created_at, relays: results }));
  process.exitCode = ok ? 0 : 1;
}

async function publishPassport(args) {
  if (!args.file) throw new Error('--file <passport.json> is required');
  const doc = JSON.parse(fs.readFileSync(args.file, 'utf8'));
  if (!verifyPassport(doc)) throw new Error('subject-passport signature invalid');
  const d = args.d || 'subject-passport';
  const tags = args.tags.slice();
  for (const kv of [
    ['schema', doc.schema], ['subject_id', doc.subject_id], ['pcd_digest', doc.pcd_digest],
    ['signing_pubkey', doc.signing_pubkey], ['gen', doc.gen], ['ergonomic_profile', doc.ergonomic_profile],
  ]) tags.push([kv[0], String(kv[1])]);
  await publish({ ...args, d, tags, content: JSON.stringify(doc) });
}

async function waitEvent(args) {
  const id = identity();
  const kind = Number(args.kind || 30078);
  const timeoutMs = Number(args.timeout || 90) * 1000;
  const where = (args.where || '').split('=');
  const expect = args.expect || '';
  const since = Math.floor(Date.now() / 1000) - Number(args.lookback || 3600);
  let found = null;
  const matches = (ev) => {
    if (!checkEvent(ev)) return false;
    if (ev.kind !== kind || ev.pubkey !== id.pubkey) return false;
    const dtag = (ev.tags || []).find((t) => t[0] === 'd');
    if (!dtag || dtag[1] !== args.d) return false;
    if (expect && !ev.content.includes(expect)) return false;
    let doc = null;
    try { doc = JSON.parse(ev.content); } catch {}
    if (doc && doc.schema === 'subject-passport/v1' && !verifyPassport(doc)) return false;
    if (where.length === 2 && where[0]) {
      if (!doc || String(doc[where[0]]) !== where[1]) return false;
    }
    return true;
  };
  const sockets = [];
  let timer = null;
  let poll = null;
  let pollStop = null;
  let resolveWait = null;
  const finish = (ev) => {
    if (found) return;
    found = ev;
    for (const ws of sockets) { try { ws.close(); } catch {} }
    if (timer) clearTimeout(timer);
    if (poll) clearInterval(poll);
    if (pollStop) clearTimeout(pollStop);
    if (resolveWait) resolveWait();
  };
  await new Promise((resolve) => {
    resolveWait = resolve;
    timer = setTimeout(resolve, timeoutMs);
    let pending = args.relays.length;
    for (const url of args.relays) {
      let ws;
      try { ws = new WebSocket(url); } catch { if (--pending === 0) { clearTimeout(timer); resolve(); } continue; }
      sockets.push(ws);
      const sub = 'm' + crypto.randomBytes(4).toString('hex');
      ws.onopen = () => ws.send(JSON.stringify(['REQ', sub, { kinds: [kind], '#d': [args.d], since, limit: 20 }]));
      ws.onmessage = (m) => {
        try {
          const a = JSON.parse(m.data);
          if (a[0] === 'EVENT' && matches(a[2])) finish(a[2]);
          if (a[0] === 'EOSE') { if (--pending <= 0) { clearTimeout(timer); if (!found) resolve(); } }
        } catch {}
      };
      ws.onerror = () => {};
      ws.onclose = () => { if (found) { clearTimeout(timer); resolve(); } };
    }
    poll = setInterval(() => { if (found) finish(found); }, 200);
    pollStop = setTimeout(() => clearInterval(poll), timeoutMs + 1000);
  });
  if (timer) clearTimeout(timer);
  if (poll) clearInterval(poll);
  if (pollStop) clearTimeout(pollStop);
  if (!found) {
    console.log('NOSTR_WAIT ' + JSON.stringify({ ok: false, d: args.d, timeout_s: Number(args.timeout || 90) }));
    process.exitCode = 1;
    return;
  }
  if (args.out) fs.writeFileSync(args.out, found.content);
  console.log('NOSTR_WAIT ' + JSON.stringify({ ok: true, d: args.d, id: found.id, pubkey: found.pubkey,
    created_at: found.created_at, signature_verified: true, bytes: found.content.length, out: args.out || '' }));
}

const args = parseArgs(process.argv.slice(2));
const cmd = args._[0] || args.cmd;
try {
  if (cmd === 'pub' || cmd === 'publish') await publish(args);
  else if (cmd === 'wait' || cmd === 'get') await waitEvent(args);
  else if (cmd === 'passport' || cmd === 'publish-passport') await publishPassport(args);
  else { console.error('usage: nostr_bus.mjs pub|wait|passport ...'); process.exitCode = 2; }
} catch (exc) {
  console.error('NOSTR_ERROR ' + (exc && exc.stack || exc));
  process.exitCode = 1;
}
