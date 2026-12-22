"use client";

import { authClient, usesAuthPrototype } from "@/lib/auth/client";
import { clearSpaceListCache } from "@/lib/api";

/** Neon EdDSA JWTs are three base64url segments. Opaque session tokens are not. */
export function isJwtAccessToken(value: string | null | undefined): value is string {
  if (!value) {
    return false;
  }
  const parts = value.split(".");
  return parts.length === 3 && parts.every((part) => part.length > 0);
}

/**
 * Returns a FastAPI-ready Neon Auth JWT for the current browser session.
 *
 * Prefer the `set-auth-jwt` header from getSession (SDK may also copy it onto
 * session.token). Fall back to GET /api/auth/token when the session field is
 * still the opaque cookie session token.
 */
let pendingToken: Promise<string> | null = null;
// Reuse the JWT until shortly before it expires instead of asking the auth server on every API call.
let cachedToken: { token: string; expiresAt: number } | null = null;

export function getAccessJwt(): Promise<string> {
  if (cachedToken && cachedToken.expiresAt - 60_000 > Date.now()) {
    return Promise.resolve(cachedToken.token);
  }
  if (!pendingToken) {
    const request: Promise<string> = loadAccessJwt()
      .then((token) => {
        if (pendingToken !== request) throw new Error("The Contexo session changed. Please retry.");
        cachedToken = { token, expiresAt: jwtExpiresAt(token) };
        return token;
      })
      .finally(() => { if (pendingToken === request) pendingToken = null; });
    pendingToken = request;
  }
  return pendingToken;
}

/** Call on sign-out so another account in this tab never reuses the old token. */
export function clearAccessJwt(): void {
  cachedToken = null;
  pendingToken = null;
  clearSpaceListCache();
}
if (typeof window !== "undefined") window.addEventListener("contexo-auth-rejected", clearAccessJwt);

function jwtExpiresAt(token: string): number {
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: unknown };
    return typeof payload.exp === "number" ? payload.exp * 1000 : 0;
  } catch {
    return 0; // Unknown expiry: do not cache.
  }
}

async function loadAccessJwt(): Promise<string> {
  let headerJwt: string | null = null;

  const { data, error } = await authClient.getSession({
    fetchOptions: {
      onSuccess(ctx) {
        headerJwt = ctx.response.headers.get("set-auth-jwt");
      },
    },
  });

  if (error) {
    throw new Error(error.message || "Could not load Contexo session.");
  }
  if (!data?.session) {
    throw new Error("Sign in to Contexo first.");
  }

  if (isJwtAccessToken(headerJwt)) {
    return headerJwt;
  }
  if (isJwtAccessToken(data.session.token)) {
    return data.session.token;
  }

  let response: Response | undefined;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      response = await fetch(usesAuthPrototype ? "/api/auth-prototype/token" : "/api/auth/token", {
        method: "GET",
        credentials: "include",
        headers: { Accept: "application/json" },
      });
      if (response.status < 500) break;
    } catch {
      response = undefined;
    }
    if (attempt < 2) await new Promise((resolve) => setTimeout(resolve, 300 * (attempt + 1)));
  }
  if (!response || response.status >= 500) {
    throw new Error("Authentication service is temporarily unavailable. Please retry.");
  }
  if (!response.ok) {
    throw new Error(
      `Could not issue access token (HTTP ${response.status}). Sign in again and retry.`,
    );
  }

  const payload = (await response.json()) as { token?: unknown };
  const token = typeof payload.token === "string" ? payload.token : null;
  if (!isJwtAccessToken(token)) {
    throw new Error("Auth server did not return a JWT access token.");
  }
  return token;
}
