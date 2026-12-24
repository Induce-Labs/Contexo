"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useActionState, useEffect, useState } from "react";

import { authClient } from "@/lib/auth/client";
import { markDashboardSignIn } from "@/lib/auth/extension-bridge";
import { dashboardSignInPath, safeInternalPath } from "@/lib/auth/redirects";

import { signInWithEmail } from "./actions";

export default function SignInPage() {
  const router = useRouter();
  const [state, formAction, isPending] = useActionState(signInWithEmail, null);
  const [googleError, setGoogleError] = useState<string | null>(null);
  const [googlePending, setGooglePending] = useState(false);
  const [oauthErrorMessage, setOauthErrorMessage] = useState<string | null>(null);
  const [nextPath, setNextPath] = useState("/recents");
  const [chooseAccount, setChooseAccount] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const next = safeInternalPath(params.get("next"));
    setNextPath(next);
    const switchingExtensionAccount = params.get("choose_account") === "1" && next.startsWith("/auth/extension?");
    setChooseAccount(switchingExtensionAccount);

    const oauthError = params.get("error");
    const oauthErrorDescription = params.get("error_description");
    const message =
      oauthError === "access_denied"
        ? "Google sign-in was cancelled."
        : oauthError === "account_not_linked"
        ? "An account with this email is already in use. Sign in with your email and password."
        : oauthErrorDescription || (oauthError ? "Google sign-in failed." : null);
    setOauthErrorMessage(message);
    if (switchingExtensionAccount) return;

    // If a session already exists (e.g. successful OAuth landing), leave the sign-in page.
    void (async () => {
      try {
        const { data } = await authClient.getSession();
        if (data?.session && !oauthError) {
          router.replace(next);
        }
      } catch {
        // Ignore session probe failures; user can still sign in manually.
      }
    })();
  }, [router]);

  async function onGoogleSignIn() {
    setGooglePending(true);
    setGoogleError(null);
    try {
      const errorCallback = `/auth/sign-in?${chooseAccount ? "choose_account=1&" : ""}next=${encodeURIComponent(nextPath)}`;
      markDashboardSignIn(nextPath);
      const { error } = await authClient.signIn.social({
        provider: "google",
        callbackURL: dashboardSignInPath(nextPath),
        errorCallbackURL: errorCallback,
        ...(chooseAccount ? { additionalParams: { prompt: "select_account" } } : {}),
      });
      if (error) {
        setGoogleError(error.message || "Google sign-in failed.");
      }
    } catch (error) {
      setGoogleError(error instanceof Error ? error.message : "Google sign-in failed.");
    } finally {
      setGooglePending(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center px-6 py-12">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">Sign in to Contexo</h1>
      <p className="mt-2 text-sm text-muted">
        Use your Contexo account to open Collection, Spaces, Recents, and Connections.
      </p>

      <form action={formAction} onSubmit={() => markDashboardSignIn(nextPath)} className="mt-8 flex flex-col gap-4">
        <input type="hidden" name="next" value={nextPath} />
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="font-medium text-foreground">Email</span>
          <input
            name="email"
            type="email"
            required
            autoComplete="email"
            suppressHydrationWarning
            className="rounded-xl border border-border bg-surface px-3 py-2.5 text-foreground outline-none transition focus:border-ink/40 focus:ring-2 focus:ring-accent"
          />
        </label>
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="font-medium text-foreground">Password</span>
          <input
            name="password"
            type="password"
            required
            autoComplete="current-password"
            suppressHydrationWarning
            className="rounded-xl border border-border bg-surface px-3 py-2.5 text-foreground outline-none transition focus:border-ink/40 focus:ring-2 focus:ring-accent"
          />
        </label>

        {(state?.error || oauthErrorMessage || googleError) && (
          <p className="text-sm text-[var(--danger)]" role="alert">
            {state?.error || oauthErrorMessage || googleError}
          </p>
        )}

        <button
          type="submit"
          disabled={isPending}
          suppressHydrationWarning
          className="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink transition hover:opacity-90 disabled:opacity-60"
        >
          {isPending ? "Signing in…" : "Sign in"}
        </button>
      </form>

      <button
        type="button"
        onClick={onGoogleSignIn}
        disabled={googlePending}
        suppressHydrationWarning
        className="mt-3 w-full rounded-full border border-border bg-surface px-4 py-2.5 text-sm font-semibold text-foreground transition hover:bg-accent-soft disabled:opacity-60"
      >
        {googlePending ? "Redirecting…" : "Continue with Google"}
      </button>

      <p className="mt-6 text-sm text-muted">
        No account yet?{" "}
        <Link
          href={`/auth/sign-up?next=${encodeURIComponent(nextPath)}`}
          className="font-semibold text-foreground underline decoration-accent decoration-2 underline-offset-4 hover:decoration-ink"
        >
          Create one
        </Link>
      </p>
    </div>
  );
}
