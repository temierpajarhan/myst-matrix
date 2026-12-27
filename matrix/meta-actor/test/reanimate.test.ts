// Determinism tests for POST /reanimate. No Cloudflare runtime: a fake store is used.
import test from "node:test";
import assert from "node:assert/strict";

import worker, { reanimate, type Env, type ReanimateStore } from "../src/index.ts";

function fakeEnv(token = "tick-token-123"): Env {
  return {
    META_ACTOR: {} as Env["META_ACTOR"],
    REANIMATOR_TICK_TOKEN: token,
  };
}

interface FakeNamespace {
  namespace: Env["META_ACTOR"];
  calls: string[];
}

/// Durable Object stub that records forwarded paths and answers 200.
function fakeNamespace(): FakeNamespace {
  const calls: string[] = [];
  const stub = {
    fetch: async (req: Request): Promise<Response> => {
      calls.push(`${req.method} ${new URL(req.url).pathname}`);
      return new Response('{"ok":true}', {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    },
  };
  const namespace = {
    idFromName: (name: string) => name,
    get: () => stub,
  } as unknown as Env["META_ACTOR"];
  return { namespace, calls };
}

function workerEnv(token = "tick-token-123"): { env: Env; fake: FakeNamespace } {
  const fake = fakeNamespace();
  return { fake, env: { META_ACTOR: fake.namespace, REANIMATOR_TICK_TOKEN: token } };
}

function request(path: string, init: RequestInit = {}): Request {
  return new Request(`https://meta-actor.example${path}`, init);
}

function fakeStore(): ReanimateStore & { marks: string[] } {
  let gen = 5;
  const marks = new Set<string>();
  return {
    marks: [] as string[],
    gen: () => gen,
    seen: (key: string) => {
      if (marks.has(key)) return true;
      marks.add(key);
      return false;
    },
    nextGen: () => {
      gen += 1;
      return gen;
    },
  };
}

function headers(map: Record<string, string>): Headers {
  const h = new Headers();
  for (const [k, v] of Object.entries(map)) h.set(k, v);
  return h;
}

test("fresh tick returns the exact deterministic body", async () => {
  const res = reanimate(fakeEnv(), headers({ Authorization: "Bearer tick-token-123",
    "Idempotency-Key": "gen-5" }), fakeStore());
  assert.equal(res.status, 200);
  assert.equal(await res.text(), '{"ok":true}');
});

test("replayed Idempotency-Key returns byte-identical body", async () => {
  const store = fakeStore();
  const h = headers({ Authorization: "Bearer tick-token-123", "Idempotency-Key": "gen-5" });
  const first = await reanimate(fakeEnv(), h, store).text();
  const second = await reanimate(fakeEnv(), h, store).text();
  assert.equal(first, second);
  assert.equal(first, '{"ok":true}');
});

test("missing Idempotency-Key is rejected", async () => {
  const res = reanimate(fakeEnv(), headers({ Authorization: "Bearer tick-token-123" }), fakeStore());
  assert.equal(res.status, 400);
});

test("wrong token is rejected and ACTOR_AUTH_TOKEN is not accepted", async () => {
  const env = fakeEnv();
  env.ACTOR_AUTH_TOKEN = "actor-token";
  const res = reanimate(env, headers({ Authorization: "Bearer actor-token",
    "Idempotency-Key": "gen-5" }), fakeStore());
  assert.equal(res.status, 401);
});

// --- external worker handler (default export) -----------------------------

const TICK = "tick-token-123";
const tickHeaders = { Authorization: `Bearer ${TICK}`, "Idempotency-Key": "gen-5" };

test("worker forwards POST /reanimate when the tick token matches", async () => {
  const { env, fake } = workerEnv();
  const res = await worker.fetch(request("/reanimate", { method: "POST", headers: tickHeaders }), env);
  assert.equal(res.status, 200);
  assert.deepEqual(fake.calls, ["POST /reanimate"]);
});

for (const [method, path] of [
  ["GET", "/capsule"],
  ["POST", "/capsule"],
  ["POST", "/pulse"],
  ["POST", "/tick"],
  ["POST", "/rpc"],
  ["GET", "/bus_pointers"],
] as const) {
  test(`worker rejects the tick token on ${method} ${path}`, async () => {
    const { env, fake } = workerEnv();
    const res = await worker.fetch(
      request(path, { method, headers: { Authorization: `Bearer ${TICK}` } }), env);
    assert.equal(res.status, 403);
    assert.equal(fake.calls.length, 0); // request never reached the Durable Object
  });
}

test("worker still forwards non-tick routes with the actor token", async () => {
  const { env, fake } = workerEnv();
  const res = await worker.fetch(
    request("/capsule", { headers: { Authorization: "Bearer actor-token" } }), env);
  assert.equal(res.status, 200);
  assert.deepEqual(fake.calls, ["GET /capsule"]);
});

test("worker without a configured tick token does not block anything", async () => {
  const { env, fake } = workerEnv("");
  const res = await worker.fetch(request("/capsule", { method: "GET" }), env);
  assert.equal(res.status, 200);
  assert.deepEqual(fake.calls, ["GET /capsule"]);
});

test("disabled reanimator answers 503", async () => {
  const res = reanimate(fakeEnv(""), headers({ Authorization: "Bearer x",
    "Idempotency-Key": "gen-1" }), fakeStore());
  assert.equal(res.status, 503);
});
