// Meta-actor: single Durable Object that keeps the shared state capsule,
// answers /capsule and /pulse, proxies JSON-RPC to Polygon, and wakes on an
// alarm to run a Continuous-Flow-Control (CfC) step.

export interface Env {
  META_ACTOR: DurableObjectNamespace;
  UPSTREAM_RPCS?: string;
  AKASH_CONSOLE_URL?: string;
  TRIAL_TTL_SECONDS?: string;
  HANDOFF_LEAD_SECONDS?: string;
  ACTOR_AUTH_TOKEN?: string;
  AKASH_ROTATE_WEBHOOK?: string;
  REANIMATOR_TICK_TOKEN?: string;
}

export interface BusPointers {
  telegram_file_id?: string;
  nostr_event_id?: string;
  arweave_tx_id?: string;
  [key: string]: unknown;
}

export interface ReanimateStore {
  gen(): number;
  seen(key: string, gen: number): boolean;
  nextGen(): number;
}

/** Strictly deterministic reply: the same Idempotency-Key always returns these bytes. */
const REANIMATE_OK = '{"ok":true}';

export function requestToken(headers: Headers): string {
  const auth = (headers.get("Authorization") || "").trim();
  const bearer = auth.toLowerCase().startsWith("bearer ") ? auth.slice(7).trim() : "";
  return bearer || (headers.get("X-Reanimator-Token") || "").trim();
}

/** Scoped gate: the re-animator token opens exactly one route, POST /reanimate. */
export function isReanimatorPath(method: string, path: string): boolean {
  return method.toUpperCase() === "POST" && path === "/reanimate";
}

export function reanimate(env: Env, headers: Headers, store: ReanimateStore): Response {
  const token = (env.REANIMATOR_TICK_TOKEN || "").trim();
  if (!token) return json({ error: "reanimator disabled" }, 503);
  const provided = requestToken(headers);
  if (provided !== token) return json({ error: "unauthorized" }, 401);
  const idempotencyKey = (headers.get("Idempotency-Key") || "").trim();
  if (!idempotencyKey) return json({ error: "Idempotency-Key required" }, 400);
  if (store.seen(idempotencyKey, store.gen())) {
    return new Response(REANIMATE_OK, {
      status: 200,
      headers: { "Content-Type": "application/json", "Idempotent-Replay": "true" },
    });
  }
  store.nextGen();
  return new Response(REANIMATE_OK, { status: 200, headers: { "Content-Type": "application/json" } });
}

interface Capsule {
  gen: number;
  data: unknown;
  trialExpiresAt?: number;
  updatedAt: number;
}

interface Pulse {
  gen: number;
  nodeId?: string;
  status?: string;
  at: number;
  [key: string]: unknown;
}

const DEFAULT_UPSTREAMS = [
  "https://polygon-rpc.com",
  "https://rpc.ankr.com/polygon",
  "https://polygon-bor-rpc.publicnode.com",
];

function upstreams(env: Env): string[] {
  const raw = (env.UPSTREAM_RPCS || "").trim();
  const items = raw ? raw.split(",").map((s) => s.trim()).filter(Boolean) : [];
  return items.length ? items : DEFAULT_UPSTREAMS;
}

function isProviderError(body: string): boolean {
  try {
    const data = JSON.parse(body) as { error?: { message?: string } };
    const msg = String(data?.error?.message || "").toLowerCase();
    return ["api key", "tenant disabled", "rate limit", "too many requests"].some((s) =>
      msg.includes(s)
    );
  } catch {
    return false;
  }
}

function authorized(request: Request, env: Env): boolean {
  const token = (env.ACTOR_AUTH_TOKEN || "").trim();
  if (!token) return true;
  const header = request.headers.get("Authorization") || "";
  return header === `Bearer ${token}`;
}

function json(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

async function proxyRpc(env: Env, body: string): Promise<Response> {
  const list = upstreams(env);
  const errors: string[] = [];
  for (const up of list) {
    try {
      const res = await fetch(up, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      });
      const text = await res.text();
      if (res.status >= 400 || (res.status === 200 && isProviderError(text))) {
        errors.push(`${up}: HTTP ${res.status}`);
        continue;
      }
      return new Response(text, {
        status: res.status,
        headers: { "Content-Type": "application/json" },
      });
    } catch (exc) {
      errors.push(`${up}: ${String(exc)}`);
    }
  }
  return json({ error: "all upstreams failed", details: errors }, 502);
}

export class MetaActor implements DurableObject {
  private readonly state: DurableObjectState;
  private readonly env: Env;
  private readonly sql: SqlStorage;

  constructor(state: DurableObjectState, env: Env) {
    this.state = state;
    this.env = env;
    this.sql = state.storage.sql;
    this.sql.exec(
      "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    );
    this.sql.exec(
      "CREATE TABLE IF NOT EXISTS reanimate (key TEXT PRIMARY KEY, gen INTEGER NOT NULL, at INTEGER NOT NULL)"
    );
    // Make sure an alarm is pending.
    void this.ensureAlarm();
  }

  private async ensureAlarm(): Promise<void> {
    const existing = await this.state.storage.getAlarm();
    if (existing === null) {
      await this.state.storage.setAlarm(Date.now() + 60_000);
    }
  }

  private getRaw(key: string): string | null {
    const rows = [...this.sql.exec("SELECT value FROM kv WHERE key = ?", key)];
    if (rows.length === 0) return null;
    return String((rows[0] as { value: string }).value);
  }

  private getJson<T>(key: string, fallback: T): T {
    const raw = this.getRaw(key);
    if (raw === null) return fallback;
    try {
      return JSON.parse(raw) as T;
    } catch {
      return fallback;
    }
  }

  private setJson(key: string, value: unknown): void {
    this.sql.exec(
      "INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
      key,
      JSON.stringify(value)
    );
  }

  private currentGen(): number {
    const g = this.getJson<number>("gen", 0);
    return typeof g === "number" ? g : 0;
  }

  private async runCfcStep(): Promise<void> {
    const step = this.getJson<number>("step", 0) + 1;
    this.setJson("step", step);
    this.setJson("lastStepAt", Date.now());

    const capsule = this.getJson<Capsule | null>("capsule", null);
    if (capsule && capsule.trialExpiresAt) {
      const lead = Number(this.env.HANDOFF_LEAD_SECONDS || "1800");
      const now = Date.now();
      if (capsule.trialExpiresAt - now <= lead * 1000) {
        // Mark rotation as needed; orchestrator polls /capsule and acts.
        const meta = (capsule.data && typeof capsule.data === "object"
          ? (capsule.data as Record<string, unknown>)
          : {}) as Record<string, unknown>;
        meta.rotateNeeded = true;
        capsule.data = meta;
        this.setJson("capsule", capsule);
      }
    }

    // Optional webhook to trigger an external rotator.
    const webhook = (this.env.AKASH_ROTATE_WEBHOOK || "").trim();
    if (webhook && capsule?.data && (capsule.data as Record<string, unknown>).rotateNeeded) {
      try {
        await fetch(webhook, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ gen: capsule.gen, reason: "trial-expiring" }) });
      } catch {
        // ignore
      }
    }
  }

  async alarm(): Promise<void> {
    await this.runCfcStep();
    await this.state.storage.setAlarm(Date.now() + 60_000);
  }

  async fetch(request: Request): Promise<Response> {
    await this.ensureAlarm();
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    // Health
    if (request.method === "GET" && path === "/health") {
      return json({
        status: "ok",
        gen: this.currentGen(),
        step: this.getJson<number>("step", 0),
        upstreams: upstreams(this.env),
      });
    }

    // RPC proxy
    if (path === "/rpc") {
      if (request.method !== "POST") return json({ error: "method not allowed" }, 405);
      const body = await request.text();
      return proxyRpc(this.env, body);
    }

    // Capsule read
    if (request.method === "GET" && path === "/capsule") {
      if (!authorized(request, this.env)) return json({ error: "unauthorized" }, 401);
      return json({
        gen: this.currentGen(),
        capsule: this.getJson<unknown>("capsule", null),
        pulse: this.getJson<unknown>("pulse", null),
        bus_pointers: this.getJson<BusPointers>("bus_pointers", {}),
        step: this.getJson<number>("step", 0),
        lastStepAt: this.getJson<number>("lastStepAt", 0),
      });
    }

    // Capsule write (push)
    if (request.method === "POST" && path === "/capsule") {
      if (!authorized(request, this.env)) return json({ error: "unauthorized" }, 401);
      let body: { gen?: number; capsule?: unknown; trialExpiresAt?: number;
        bus_pointers?: BusPointers } = {};
      try {
        body = (await request.json()) as typeof body;
      } catch {
        return json({ error: "invalid json" }, 400);
      }
      const current = this.currentGen();
      const incoming = typeof body.gen === "number" ? body.gen : current + 1;
      if (incoming <= current) {
        return json({ error: "STALE_CLONE_REJECTED", current_gen: current }, 409);
      }
      const capsule: Capsule = {
        gen: incoming,
        data: body.capsule ?? null,
        trialExpiresAt: body.trialExpiresAt,
        updatedAt: Date.now(),
      };
      const pointers: BusPointers = body.bus_pointers && typeof body.bus_pointers === "object"
        ? body.bus_pointers : this.getJson<BusPointers>("bus_pointers", {});
      this.setJson("gen", incoming);
      this.setJson("capsule", capsule);
      this.setJson("bus_pointers", pointers);
      this.setJson("pulse", { gen: incoming, at: Date.now(), status: "pushed" });
      return json({ ok: true, gen: incoming, bus_pointers: pointers });
    }

    // Re-animator tick from the ICP canister (idempotent, deterministic reply).
    if (request.method === "POST" && path === "/reanimate") {
      const store: ReanimateStore = {
        gen: () => this.currentGen(),
        seen: (key: string, gen: number) => {
          const rows = [...this.sql.exec("SELECT key FROM reanimate WHERE key = ?", key)];
          if (rows.length > 0) return true;
          this.sql.exec("INSERT INTO reanimate (key, gen, at) VALUES (?, ?, ?)",
            key, gen, Date.now());
          this.sql.exec("DELETE FROM reanimate WHERE at < ?", Date.now() - 30 * 24 * 3600 * 1000);
          return false;
        },
        nextGen: () => {
          const current = this.currentGen();
          const next = current + 1;
          const capsule = this.getJson<Capsule | null>("capsule", null);
          if (capsule) {
            capsule.gen = next;
            capsule.updatedAt = Date.now();
            this.setJson("capsule", capsule);
          }
          this.setJson("gen", next);
          this.setJson("pulse", { gen: next, at: Date.now(), status: "reanimated" });
          return next;
        },
      };
      return reanimate(this.env, request.headers, store);
    }

    // Bus pointers (telegram / nostr / arweave) of the latest generation.
    if (request.method === "GET" && path === "/bus_pointers") {
      if (!authorized(request, this.env)) return json({ error: "unauthorized" }, 401);
      return json({ gen: this.currentGen(),
        bus_pointers: this.getJson<BusPointers>("bus_pointers", {}) });
    }

    // Pulse (heartbeat)
    if (request.method === "POST" && path === "/pulse") {
      if (!authorized(request, this.env)) return json({ error: "unauthorized" }, 401);
      let body: Record<string, unknown> = {};
      try {
        body = (await request.json()) as Record<string, unknown>;
      } catch {
        body = {};
      }
      const current = this.currentGen();
      if (typeof body.gen === "number" && (body.gen as number) < current) {
        return json({ error: "STALE_CLONE_REJECTED", current_gen: current }, 409);
      }
      const pulse: Pulse = {
        ...(body as Pulse),
        gen: current,
        at: Date.now(),
      };
      this.setJson("pulse", pulse);
      return json({ ok: true, gen: current });
    }

    return json({ error: "not found" }, 404);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    // Re-animator token scope: it must never read or write the capsule, the
    // pulse, RPC, bus pointers or any tick route. Only POST /reanimate passes.
    const tick = (env.REANIMATOR_TICK_TOKEN || "").trim();
    const provided = requestToken(request.headers);
    if (tick && provided === tick && !isReanimatorPath(request.method, path)) {
      return json({ error: "token_scope_violation", scope: "reanimator_tick_only" }, 403);
    }
    const id = env.META_ACTOR.idFromName("singleton");
    const stub = env.META_ACTOR.get(id);
    return stub.fetch(request);
  },
};
