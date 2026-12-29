/**
 * intake-pilot-gate — Cloudflare Worker + Durable Object rate limiter for the
 * live demo (docs/SPEC.md §7.3).
 *
 * - Per-IP cap (default 10/day) and global cap (default 200/day), UTC reset.
 * - CORS limited to the single allowed Vercel origin.
 * - Adds the `x-intake-demo-key` header (Worker secret INTAKE_DEMO_KEY) and
 *   forwards the request to the Vercel `/api/extract` route.
 * - Over cap → 429 JSON.
 */

export interface Env {
  GATE_COUNTER: DurableObjectNamespace;
  EXTRACT_URL: string;
  ALLOWED_ORIGIN: string;
  INTAKE_DEMO_KEY: string;
  PER_IP_DAILY_CAP?: string;
  GLOBAL_DAILY_CAP?: string;
}

interface ConsumeRequest {
  ip: string;
  day: string;
  perIpCap: number;
  globalCap: number;
}

interface ConsumeDecision {
  allowed: boolean;
  reason?: "ip" | "global";
  ipCount: number;
  globalCount: number;
}

function corsHeaders(allowedOrigin: string): Record<string, string> {
  return {
    "Access-Control-Allow-Origin": allowedOrigin,
    "Vary": "Origin",
  };
}

function jsonResponse(body: unknown, status: number, headers: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...headers },
  });
}

function utcDay(now: Date): string {
  return now.toISOString().slice(0, 10);
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const origin = request.headers.get("Origin") ?? "";
    const allowedOrigin = env.ALLOWED_ORIGIN;
    const cors = corsHeaders(allowedOrigin);

    if (request.method === "OPTIONS") {
      if (origin !== allowedOrigin) {
        return new Response(null, { status: 403, headers: cors });
      }
      return new Response(null, {
        status: 204,
        headers: {
          ...cors,
          "Access-Control-Allow-Methods": "POST, OPTIONS",
          "Access-Control-Allow-Headers": "content-type",
          "Access-Control-Max-Age": "86400",
        },
      });
    }

    if (request.method !== "POST") {
      return jsonResponse({ error: "method not allowed" }, 405, { ...cors, Allow: "POST, OPTIONS" });
    }
    if (origin !== allowedOrigin) {
      return jsonResponse({ error: "forbidden origin" }, 403, cors);
    }

    const perIpCap = Number(env.PER_IP_DAILY_CAP ?? "10");
    const globalCap = Number(env.GLOBAL_DAILY_CAP ?? "200");
    const ip = request.headers.get("CF-Connecting-IP") ?? "unknown";
    const day = utcDay(new Date());

    const stub = env.GATE_COUNTER.get(env.GATE_COUNTER.idFromName("global"));
    let decision: ConsumeDecision;
    try {
      const counterResponse = await stub.fetch("https://gate.internal/consume", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ ip, day, perIpCap, globalCap } satisfies ConsumeRequest),
      });
      decision = (await counterResponse.json()) as ConsumeDecision;
    } catch {
      return jsonResponse({ error: "gate unavailable" }, 503, cors);
    }

    if (!decision.allowed) {
      return jsonResponse(
        {
          error: "daily demo limit reached",
          scope: decision.reason,
          per_ip_daily_cap: perIpCap,
          global_daily_cap: globalCap,
          reset: "UTC midnight",
        },
        429,
        { ...cors, "Retry-After": "3600" },
      );
    }

    let body: string;
    try {
      body = await request.text();
    } catch {
      return jsonResponse({ error: "invalid body" }, 400, cors);
    }

    let upstream: Response;
    try {
      upstream = await fetch(env.EXTRACT_URL, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-intake-demo-key": env.INTAKE_DEMO_KEY,
          "user-agent": "intake-pilot-gate/0.1",
        },
        body,
      });
    } catch {
      return jsonResponse({ error: "extract service unreachable" }, 502, cors);
    }
    const text = await upstream.text();
    return new Response(text, {
      status: upstream.status,
      headers: {
        ...cors,
        "content-type": upstream.headers.get("content-type") ?? "application/json",
      },
    });
  },
};

/**
 * Durable Object with a single global instance: per-day counters in DO storage.
 * Durable Object input gates serialize storage get/put pairs per request, so
 * the check-and-increment is race-free without an explicit transaction.
 */
export class GateCounter {
  constructor(private readonly state: DurableObjectState) {}

  async fetch(request: Request): Promise<Response> {
    const { ip, day, perIpCap, globalCap } = (await request.json()) as ConsumeRequest;
    const ipKey = `ip:${day}:${ip}`;
    const globalKey = `global:${day}`;
    const ipCount = (await this.state.storage.get<number>(ipKey)) ?? 0;
    const globalCount = (await this.state.storage.get<number>(globalKey)) ?? 0;

    if (ipCount >= perIpCap) {
      return Response.json({ allowed: false, reason: "ip", ipCount, globalCount } satisfies ConsumeDecision);
    }
    if (globalCount >= globalCap) {
      return Response.json({ allowed: false, reason: "global", ipCount, globalCount } satisfies ConsumeDecision);
    }
    await this.state.storage.put(ipKey, ipCount + 1);
    await this.state.storage.put(globalKey, globalCount + 1);
    return Response.json({
      allowed: true,
      ipCount: ipCount + 1,
      globalCount: globalCount + 1,
    } satisfies ConsumeDecision);
  }
}
