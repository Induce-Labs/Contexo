"use client";

import Link from "next/link";
import { useActionState, useEffect, useState } from "react";

import { safeInternalPath } from "@/lib/auth/redirects";
import { usesAuthPrototype } from "@/lib/auth/client";

import { signUpWithEmail } from "./actions";

export default function SignUpPage() {
  const [state, formAction, isPending] = useActionState(signUpWithEmail, null);
  const [nextPath, setNextPath] = useState("/recents");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setNextPath(safeInternalPath(params.get("next")));
  }, []);

  if (usesAuthPrototype) {
    return (
      <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center gap-4 px-6 py-12">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">Create your account</h1>
        <p className="text-sm text-muted">Create an account with Google. Email and password registration will be available after email verification is configured.</p>
        <Link className="rounded-full bg-ink px-4 py-2.5 text-center text-sm font-semibold text-on-ink" href={`/auth/sign-in?next=${encodeURIComponent(nextPath)}`}>Continue to sign in</Link>
      </div>
    );
  }

  return (
    <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center px-6 py-12">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">Create your account</h1>
      <p className="mt-2 text-sm text-muted">
        Save and organise information across Collection, Spaces, Recents, and Connections.
      </p>

      <form action={formAction} className="mt-8 flex flex-col gap-4">
        <input type="hidden" name="next" value={nextPath} />
        <label className="flex flex-col gap-1.5 text-sm">
          <span className="font-medium text-foreground">Name</span>
          <input
            name="name"
            type="text"
            required
            autoComplete="name"
            suppressHydrationWarning
            className="rounded-xl border border-border bg-surface px-3 py-2.5 text-foreground outline-none transition focus:border-ink/40 focus:ring-2 focus:ring-accent"
          />
        </label>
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
            minLength={8}
            autoComplete="new-password"
            suppressHydrationWarning
            className="rounded-xl border border-border bg-surface px-3 py-2.5 text-foreground outline-none transition focus:border-ink/40 focus:ring-2 focus:ring-accent"
          />
        </label>

        {state?.error ? (
          <p className="text-sm text-[var(--danger)]" role="alert">
            {state.error}
          </p>
        ) : null}

        <button
          type="submit"
          disabled={isPending}
          suppressHydrationWarning
          className="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink transition hover:opacity-90 disabled:opacity-60"
        >
          {isPending ? "Creating account…" : "Create account"}
        </button>
      </form>

      <p className="mt-6 text-sm text-muted">
        Already have an account?{" "}
        <Link
          href={`/auth/sign-in?next=${encodeURIComponent(nextPath)}`}
          className="font-semibold text-foreground underline decoration-accent decoration-2 underline-offset-4 hover:decoration-ink"
        >
          Sign in
        </Link>
      </p>
    </div>
  );
}
