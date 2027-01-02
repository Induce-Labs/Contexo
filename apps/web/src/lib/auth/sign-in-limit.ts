/**
 * Limits password attempts in every sign-in mode.
 *
 * Better Auth's own limiter runs only in its HTTP router, so server code that calls `auth.api.signInEmail` (the
 * sign-in form) skips it. The hooks here run for both.
 *
 * Attempts are counted per address and account together, so failures from one address never block another. When many
 * addresses attack one account, each address gets fewer tries, but a new address always gets some: nobody can lock
 * the owner out from elsewhere. Counts live in this process's memory.
 */
import { createHash } from "node:crypto";

import { APIError, createAuthMiddleware, getIP } from "better-auth/api";

const WINDOW_MS = 15 * 60_000;
const MAX_KEYS = 50_000;

export const LIMITS = {
  /** Failures for one account from one address. */
  pair: 5,
  /** The same, while the account is under attack from many addresses. */
  pairUnderAttack: 2,
  /** Failures for one account, from everywhere, that count as an attack. */
  attack: 50,
  /** Failures from one address across all accounts. */
  address: 30,
  /** Failures for one account when addresses cannot be trusted. Shared by everyone, so it is higher. */
  accountOnly: 20,
};

export const TOO_MANY_ATTEMPTS = "Too many attempts. Wait 15 minutes and try again.";

export class AttemptCounter {
  private counts = new Map<string, { count: number; until: number }>();

  // Keeps its place between evictions. Starting from the front each time would rescan everything already deleted.
  private oldest = this.counts.entries();

  get size() {
    return this.counts.size;
  }

  private read(key: string, now: number): number {
    const entry = this.counts.get(key);
    return entry && entry.until > now ? entry.count : 0;
  }

  private add(key: string, now: number) {
    const entry = this.counts.get(key);
    if (entry && entry.until > now) {
      entry.count += 1;
      return;
    }
    this.counts.delete(key);
    if (this.counts.size >= MAX_KEYS) this.makeRoom(now);
    this.counts.set(key, { count: 1, until: now + WINDOW_MS });
  }

  /**
   * Drops one entry, the oldest first. Entries with several failures are passed over, so that filling the memory with
   * one-off attempts cannot reset the count for an account under attack.
   */
  private makeRoom(now: number) {
    for (let passed = 0; ; passed += 1) {
      let next = this.oldest.next();
      if (next.done) next = (this.oldest = this.counts.entries()).next();
      const [key, entry] = next.value!;
      this.counts.delete(key);
      if (entry.until <= now || entry.count < LIMITS.pair || passed >= 100) return;
      this.counts.set(key, entry);
    }
  }

  private keys(address: string | null, email: unknown) {
    const account = createHash("sha256").update(String(email ?? "").trim().toLowerCase()).digest("base64url");
    return { account: `account:${account}`, pair: `pair:${address}:${account}`, address: `address:${address}` };
  }

  /**
   * Counts an attempt before the password is checked, so parallel requests cannot slip through together.
   * Returns false, counting nothing, when the attempt must be refused.
   */
  begin(address: string | null, email: unknown, now = Date.now()): boolean {
    const keys = this.keys(address, email);
    const onAccount = this.read(keys.account, now);
    if (address === null) {
      if (onAccount >= LIMITS.accountOnly) return false;
    } else {
      const allowed = onAccount >= LIMITS.attack ? LIMITS.pairUnderAttack : LIMITS.pair;
      if (this.read(keys.pair, now) >= allowed || this.read(keys.address, now) >= LIMITS.address) return false;
      this.add(keys.pair, now);
      this.add(keys.address, now);
    }
    this.add(keys.account, now);
    return true;
  }

  /** A correct password: forget this address's failures for the account, and do not count the attempt elsewhere. */
  succeed(address: string | null, email: unknown) {
    const keys = this.keys(address, email);
    this.counts.delete(keys.pair);
    for (const key of [keys.account, keys.address]) {
      const entry = this.counts.get(key);
      if (entry && --entry.count <= 0) this.counts.delete(key);
    }
  }
}

// Next.js can load this module once per route. They must share one set of counts.
const shared = globalThis as typeof globalThis & { contexoSignInAttempts?: AttemptCounter };
export const signInAttempts = (shared.contexoSignInAttempts ??= new AttemptCounter());

/**
 * The visitor's address from a header the hosting platform or proxy sets, or null when there is none to trust.
 * `x-forwarded-for` is safe on Vercel, which replaces whatever the visitor sent.
 */
export function clientAddress(headers: Headers | undefined, header: string | null = "x-forwarded-for"): string | null {
  if (!headers || !header) return null;
  return getIP(headers, { advanced: { ipAddress: { ipAddressHeaders: [header] } } });
}

/** Better Auth hooks for self-hosted sign-in. They cover the sign-in form and the HTTP endpoints alike. */
export function signInLimitHooks(header?: string | null, counter = signInAttempts) {
  return {
    before: createAuthMiddleware(async (ctx) => {
      const address = clientAddress(ctx.headers, header);
      const refused = ctx.path === "/sign-in/email" && !counter.begin(address, ctx.body?.email);
      if (refused) throw new APIError("TOO_MANY_REQUESTS", { message: TOO_MANY_ATTEMPTS }, { "Retry-After": String(WINDOW_MS / 1000) });
    }),
    after: createAuthMiddleware(async (ctx) => {
      if (ctx.path === "/sign-in/email" && !(ctx.context.returned instanceof Error)) {
        counter.succeed(clientAddress(ctx.headers, header), ctx.body?.email);
      }
    }),
  };
}

type RouteHandler<Context> = (request: Request, context: Context) => Promise<Response>;

/**
 * The address the request will have once Neon Auth has passed it on. It joins the decoded route segments into a new
 * URL, so `sign-in/%65mail` here is `sign-in/email` there, and reading `request.url` would miss it.
 */
async function forwardedPath(request: Request, context: unknown): Promise<string> {
  const params = await (context as { params?: Promise<{ path?: string[] }> } | undefined)?.params;
  let path = new URL(params?.path ? `http://upstream/${params.path.join("/")}` : request.url).pathname;
  for (let round = 0; round < 3; round += 1) {
    try {
      path = decodeURIComponent(path);
    } catch {
      break;
    }
  }
  return path.toLowerCase().replace(/\/+/g, "/").replace(/\/$/, "");
}

/** Neon Auth accepts the same two body formats. */
async function submittedEmail(request: Request): Promise<unknown> {
  const text = await request.clone().text();
  if (request.headers.get("content-type")?.toLowerCase().includes("application/x-www-form-urlencoded")) {
    return new URLSearchParams(text).get("email") ?? undefined;
  }
  try {
    return (JSON.parse(text) as { email?: unknown } | null)?.email;
  } catch {
    return undefined;
  }
}

/** The same limit for the managed sign-in endpoint, which passes requests on to Neon Auth. */
export function limitManagedSignIn<Context>(handler: RouteHandler<Context>, counter = signInAttempts): RouteHandler<Context> {
  return async (request, context) => {
    if (!(await forwardedPath(request, context)).endsWith("/sign-in/email")) return handler(request, context);
    const email = await submittedEmail(request);
    const address = clientAddress(request.headers);
    if (!counter.begin(address, email)) {
      return Response.json(
        { code: "TOO_MANY_REQUESTS", message: TOO_MANY_ATTEMPTS },
        { status: 429, headers: { "Retry-After": String(WINDOW_MS / 1000), "Cache-Control": "no-store" } },
      );
    }
    const response = await handler(request, context);
    if (response.ok) counter.succeed(address, email);
    return response;
  };
}
