"use client";

import { FormEvent, useEffect, useState } from "react";
import { authClient, usesAuthPrototype } from "@/lib/auth/client";
import { signedOAuthQuery } from "@/lib/auth/signed-oauth-query";
import { coliftClientId } from "@/lib/auth/colift-client";

function googleSignInError(code?: string | null) {
  switch (code) {
    case "access_denied":
      return "Google sign-in was cancelled.";
    case "state_mismatch":
    case "state_not_found":
    case "invalid_signature":
      return "This authorization request is no longer valid. Start a fresh connection from your MCP client.";
    case "account_not_linked":
    case "account_already_linked":
      return "Use the Google account already linked to your Contexo account.";
    default:
      return "Google sign-in failed. If your Contexo account is shown above, you can continue with it.";
  }
}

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
  const result = await response.json() as { url?: string; error?: string };
  if (!response.ok) {
    throw new Error(result.error === "invalid_signature"
      ? "This authorization request is no longer valid. Start a fresh connection from your MCP client."
      : "The authorization could not be resumed. Restart the connection.");
  }
  if (!result.url) throw new Error("The authorization server did not return a continuation URL.");
  window.location.assign(result.url);
}

export default function McpSignIn() {
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"email" | "google" | "continue" | null>(null);
  const [existingEmail, setExistingEmail] = useState<string | null>(null);
  const [forColift, setForColift] = useState(false);

  useEffect(() => {
    void (async () => {
      const params = new URLSearchParams(window.location.search);
      const oauthError = params.get("error");
      setForColift(params.get("client_id") === coliftClientId);
      const { data } = await authClient.getSession();
      if (oauthError) setError(googleSignInError(oauthError));
      if (data?.user) {
        if (usesAuthPrototype) {
          const prompts = (params.get("prompt") ?? "").split(" ");
          if (prompts.includes("login") || prompts.includes("create") || params.has("max_age")) return;
          setExistingEmail(data.user.email);
          return;
        }
        if (!oauthError) await continueAuthorization();
      }
    })().catch(() => setError("Could not resume authorization."));
  }, []);

  async function useExistingAccount() {
    setPending("continue");
    setError("");
    try {
      await continueAuthorization();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not resume authorization.");
    } finally {
      setPending(null);
    }
  }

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
    const callback = new URL("/auth/mcp-sign-in", window.location.origin);
    callback.search = params.toString();
    setPending("google");
    setError("");
    try {
      if (usesAuthPrototype) {
        const response = await fetch("/api/auth-prototype/sign-in/social", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({
            provider: "google",
            disableRedirect: true,
            additionalParams: { prompt: "select_account" },
            oauth_query: signedOAuthQuery(callback.search),
            callbackURL: callback.href,
            errorCallbackURL: callback.href,
          }),
        });
        const result = await response.json() as { url?: string; code?: string; error?: string };
        if (!response.ok || !result.url) throw new Error(googleSignInError(result.code ?? result.error));
        const destination = new URL(result.url);
        if (destination.origin !== "https://accounts.google.com") throw new Error(googleSignInError());
        window.location.assign(destination.href);
        return;
      }
      const { error } = await authClient.signIn.social({
        provider: "google",
        callbackURL: callback.href,
        errorCallbackURL: callback.href,
      });
      if (error) setError(error.message || "Google sign-in failed. Please try again.");
    } catch (err) {
      setError(err instanceof Error ? err.message : googleSignInError());
    } finally {
      setPending(null);
    }
  }

  return <main className="mx-auto flex min-h-full max-w-md flex-col justify-center px-6 py-12">
    <h1 className="text-2xl font-semibold">{forColift ? "Sign in to coLift" : "Sign in to Contexo"}</h1>
    <p className="mt-2 text-sm text-muted">{forColift ? "Use your coLift account, the same one you use for your saved memory." : "Sign in to review what the requesting MCP client can access."}</p>
    {existingEmail ? <button type="button" disabled={pending !== null} onClick={() => void useExistingAccount()} className="mt-6 rounded-full bg-ink px-4 py-3 font-semibold text-on-ink disabled:opacity-60">Continue as {existingEmail}</button> : null}
    <form onSubmit={signIn} className="mt-6 flex flex-col gap-4">
      <label>Email<input name="email" type="email" required autoComplete="email" className="mt-2 block w-full rounded-full border border-border bg-surface px-4 py-3" /></label>
      <label>Password<input name="password" type="password" required autoComplete="current-password" className="mt-2 block w-full rounded-full border border-border bg-surface px-4 py-3" /></label>
      {error && <p role="alert" className="text-sm text-[var(--danger)]">{error}</p>}
      <button disabled={pending !== null} className="rounded-full bg-ink px-4 py-3 font-semibold text-on-ink disabled:opacity-60">{pending === "email" ? "Signing in…" : "Sign in"}</button>
    </form>
    <button type="button" onClick={() => void signInWithGoogle()} disabled={pending !== null} className="mt-3 rounded-full border border-border bg-surface px-4 py-3 font-semibold text-foreground disabled:opacity-60">
      {pending === "google" ? "Redirecting…" : "Continue with Google"}
    </button>
  </main>;
}
