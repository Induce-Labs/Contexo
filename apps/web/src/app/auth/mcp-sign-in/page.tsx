"use client";

import { FormEvent, useEffect, useState } from "react";
import { authClient, usesAuthPrototype } from "@/lib/auth/client";
import { signedOAuthQuery } from "@/lib/auth/signed-oauth-query";

async function continueAuthorization() {
  if (!usesAuthPrototype) {
    const result = await authClient.oauth2.continue({ selected: true });
    if (result.error) throw new Error("The authorization request expired. Restart the connection.");
    return;
  }
  const response = await fetch("/api/auth-prototype/oauth2/continue", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ selected: true, oauth_query: signedOAuthQuery(window.location.search) }),
  });
  if (!response.ok) throw new Error("The authorization could not be resumed. Restart the connection.");
  const result = await response.json() as { url?: string };
  if (!result.url) throw new Error("The authorization server did not return a continuation URL.");
  window.location.assign(result.url);
}

export default function McpSignIn() {
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"email" | "google" | null>(null);
  const [existingEmail, setExistingEmail] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      const params = new URLSearchParams(window.location.search);
      const oauthError = params.get("error");
      const { data } = await authClient.getSession();
      if (oauthError) {
        setError(oauthError === "access_denied" ? "Google sign-in was cancelled." : "Google sign-in failed. Please try again.");
        return;
      }
      if (data?.user) {
        if (usesAuthPrototype) {
          const prompts = (params.get("prompt") ?? "").split(" ");
          if (prompts.includes("login") || prompts.includes("create") || params.has("max_age")) return;
          setExistingEmail(data.user.email);
          return;
        }
        await continueAuthorization();
      }
    })().catch(() => setError("Could not resume authorization."));
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending("email");
    setError("");
    const form = new FormData(event.currentTarget);
    try {
      const result = await authClient.signIn.email({
        email: String(form.get("email") ?? ""), password: String(form.get("password") ?? ""),
      });
      if (result.error) throw new Error(result.error.message || "Sign-in failed.");
      if (!result.data?.redirect) {
        await continueAuthorization();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setPending(null);
    }
  }

  async function signInWithGoogle() {
    const params = new URLSearchParams(window.location.search);
    if (!params.has("sig")) {
      setError("The authorization request expired. Restart the connection.");
      return;
    }
    params.delete("error");
    params.delete("error_description");
    // If Neon returns here after Google sign-in, the session check above
    // resumes the original signed MCP request through the existing SDK.
    const callback = new URL("/auth/mcp-sign-in", window.location.origin);
    callback.search = params.toString();
    setPending("google");
    setError("");
    try {
      const { error } = await authClient.signIn.social({
        provider: "google",
        callbackURL: callback.href,
        errorCallbackURL: callback.href,
      });
      if (error) setError(error.message || "Google sign-in failed. Please try again.");
    } catch {
      setError("Google sign-in failed. Please try again.");
    } finally {
      setPending(null);
    }
  }

  return <main className="mx-auto flex min-h-full max-w-md flex-col justify-center px-6 py-12">
    <h1 className="text-2xl font-semibold">Sign in to Contexo</h1>
    <p className="mt-2 text-sm text-muted">Sign in to review what the requesting MCP client can access.</p>
    {existingEmail ? <button type="button" onClick={() => void continueAuthorization().catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not resume authorization."))} className="mt-6 rounded-full bg-ink px-4 py-3 font-semibold text-on-ink">Continue as {existingEmail}</button> : null}
    <form onSubmit={signIn} className="mt-6 flex flex-col gap-4">
      <label>Email<input name="email" type="email" required autoComplete="email" className="mt-2 block w-full rounded-xl border border-border bg-surface p-3" /></label>
      <label>Password<input name="password" type="password" required autoComplete="current-password" className="mt-2 block w-full rounded-xl border border-border bg-surface p-3" /></label>
      {error && <p role="alert" className="text-sm text-[var(--danger)]">{error}</p>}
      <button disabled={pending !== null} className="rounded-full bg-ink px-4 py-3 font-semibold text-on-ink disabled:opacity-60">{pending === "email" ? "Signing in…" : "Sign in"}</button>
    </form>
    <button type="button" onClick={() => void signInWithGoogle()} disabled={pending !== null} className="mt-3 rounded-full border border-border bg-surface px-4 py-3 font-semibold text-foreground disabled:opacity-60">
      {pending === "google" ? "Redirecting…" : "Continue with Google"}
    </button>
  </main>;
}
