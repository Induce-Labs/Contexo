"use client";

import { getAccessJwt } from "@/lib/auth/access-token";

const dashboardSignInMarker = "contexo-dashboard-sign-in";

type ChromeRuntime = {
  sendMessage: (id: string, message: unknown, callback: (response: unknown) => void) => void;
  lastError?: { message?: string };
};

export function isExtensionId(value: string | null | undefined): value is string {
  return typeof value === "string" && /^[a-p]{32}$/.test(value);
}

export function sendExtensionMessage(id: string, message: unknown): Promise<{ ok?: boolean; error?: string }> {
  const runtime = (globalThis as { chrome?: { runtime?: ChromeRuntime } }).chrome?.runtime;
  if (!runtime?.sendMessage) {
    return Promise.reject(new Error("Chrome extension messaging is unavailable. Reload the unpacked extension and try again."));
  }
  return new Promise((resolve, reject) => {
    runtime.sendMessage(id, message, (response) => {
      if (runtime.lastError?.message) reject(new Error(runtime.lastError.message));
      else resolve((response as { ok?: boolean; error?: string } | undefined) ?? {});
    });
  });
}

export async function getExtensionAccountToken(accountId?: string): Promise<string> {
  const token = await getAccessJwt();
  if (accountId) {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as { sub?: unknown };
    if (payload.sub !== accountId) throw new Error("Your Contexo account changed. Try again to choose an account.");
  }
  return token;
}

export function markDashboardSignIn(next: string): void {
  if (next.startsWith("/auth/")) return;
  try {
    window.sessionStorage.setItem(dashboardSignInMarker, String(Date.now()));
  } catch {
    // Dashboard sign-in still works if browser storage is unavailable.
  }
}

export function consumeDashboardSignIn(): boolean {
  try {
    const startedAt = Number(window.sessionStorage.getItem(dashboardSignInMarker));
    window.sessionStorage.removeItem(dashboardSignInMarker);
    return startedAt > Date.now() - 30 * 60_000;
  } catch {
    return false;
  }
}
