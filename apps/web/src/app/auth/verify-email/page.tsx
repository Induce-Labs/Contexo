"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { clearAccessJwt } from "@/lib/auth/access-token";
import { managedAuthClient as authClient, usesAuthPrototype } from "@/lib/auth/client";
import { safeInternalPath } from "@/lib/auth/redirects";

export default function VerifyEmailPage() {
  if (usesAuthPrototype) return (
    <main className="mx-auto max-w-md px-6 py-12">
      <h1 className="text-2xl font-semibold">Email verification</h1>
      <p className="mt-4 text-sm text-muted">New email and password signup is temporarily unavailable. Continue with Google.</p>
      <Link className="mt-4 inline-block underline" href="/auth/sign-in">Return to sign in</Link>
    </main>
  );
  return <ManagedVerifyEmailPage />;
}

function ManagedVerifyEmailPage() {
  const [next, setNext] = useState("/recents");
  const [email, setEmail] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const destination = safeInternalPath(new URLSearchParams(window.location.search).get("next"));
    async function loadSession() {
      try {
        const { data, error } = await authClient.getSession();
        if (!active) return;
        if (error) throw new Error(error.message || "Could not load your sign-in session.");
        if (data?.user.emailVerified) {
          window.location.replace(destination);
          return;
        }
        setEmail(data?.user.email ?? null);
      } catch (error) {
        if (active) setError(error instanceof Error ? error.message : "Could not load your sign-in session.");
      } finally {
        if (active) {
          setNext(destination);
          setLoading(false);
        }
      }
    }
    void loadSession();
    return () => { active = false; };
  }, []);

  async function sendCode() {
    if (!email) return;
    setPending(true);
    setError("");
    try {
      const { error } = await authClient.emailOtp.sendVerificationOtp({ email, type: "email-verification" });
      if (error) throw new Error(error.message || "Could not send a verification code.");
      setSent(true);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not send a verification code.");
    } finally {
      setPending(false);
    }
  }

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!email) return;
    const otp = String(new FormData(event.currentTarget).get("code") ?? "").trim();
    setPending(true);
    setError("");
    try {
      const { error } = await authClient.emailOtp.verifyEmail({ email, otp });
      if (error) throw new Error(error.message || "Could not verify that code.");
      clearAccessJwt();
      window.location.replace(next);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not verify that code.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center gap-4 px-6 py-12">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">Verify your email</h1>
      {loading ? <p className="text-sm text-muted">Checking your sign-in session…</p> : null}
      {error ? <p role="alert" className="text-sm text-[var(--danger)]">{error}</p> : null}
      {!loading && !email ? (
        <Link href={`/auth/sign-in?next=${encodeURIComponent(next)}`} className="text-sm underline">
          Sign in to verify your email
        </Link>
      ) : null}
      {email ? (
        <>
          <p className="text-sm text-muted">Verify {email} to continue to Contexo.</p>
          <button type="button" onClick={sendCode} disabled={pending} className="rounded-full border border-border px-4 py-2 text-sm font-semibold">
            {sent ? "Resend code" : "Send verification code"}
          </button>
          {sent ? <p role="status" className="text-sm text-muted">Code sent. Check your inbox and spam folder.</p> : null}
          <form onSubmit={verify} className="flex flex-col gap-3">
            <label className="flex flex-col gap-1.5 text-sm">
              Verification code
              <input name="code" inputMode="numeric" autoComplete="one-time-code" required className="rounded-full border border-border bg-surface px-4 py-2" />
            </label>
            <button disabled={pending} className="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink disabled:opacity-60">
              Verify and continue
            </button>
          </form>
        </>
      ) : null}
    </div>
  );
}
