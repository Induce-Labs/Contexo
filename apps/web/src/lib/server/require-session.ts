import { NextResponse } from "next/server";

import { getStagingAuthPrototype } from "@/lib/auth/prototype-server";
import { auth } from "@/lib/auth/server";

const CACHE_MS = 60_000;
const CACHE_LIMIT = 1000;
// A page of saved links asks for many previews at once; one session check answers them all.
const recent = new Map<string, { until: number; signedIn: Promise<boolean> }>();

async function hasSession(request: Request): Promise<boolean> {
  // The same choice of sign-in service as proxy.ts. Either way the email must be verified, as the API requires.
  const selfHosted = process.env.NEXT_PUBLIC_CONTEXO_AUTH_PROTOTYPE === "1"
    ? getStagingAuthPrototype(request) : null;
  if (selfHosted) {
    const session = await selfHosted.api.getSession({ headers: request.headers });
    return Boolean(session?.user.emailVerified);
  }
  const { data } = await auth.getSession();
  return Boolean(data?.session && data.user?.emailVerified);
}

/**
 * Wrap a preview route so only signed-in people can use it.
 *
 * These routes return public web content, never Contexo data, so any account may ask for any preview. Do not use
 * this for private data: a sign-out can take a minute to be noticed.
 */
export function withSession(handler: (request: Request) => Promise<Response>) {
  return async (request: Request): Promise<Response> => {
    const cookie = request.headers.get("cookie") ?? "";
    let signedIn = false;
    if (cookie) {
      const now = Date.now();
      let entry = recent.get(cookie);
      if (!entry || entry.until < now) {
        if (recent.size >= CACHE_LIMIT) recent.clear();
        entry = { until: now + CACHE_MS, signedIn: hasSession(request) };
        recent.set(cookie, entry);
      }
      try {
        signedIn = await entry.signedIn;
      } catch {
        signedIn = false;
      }
      // Another request may have replaced the entry while this one waited.
      if (!signedIn && recent.get(cookie) === entry) recent.delete(cookie);
    }
    if (!signedIn) {
      return NextResponse.json(
        { error: { code: "unauthorized", message: "Sign in to Contexo first." } },
        { status: 401, headers: { "Cache-Control": "no-store" } },
      );
    }
    return handler(request);
  };
}
