"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { getAccessJwt } from "@/lib/auth/access-token";
import { authClient } from "@/lib/auth/client";
import { verifyEmailPath } from "@/lib/auth/redirects";
import { signOutDashboard } from "@/lib/auth/sign-out";

type Phase = "loading" | "choosing_account" | "signing_in" | "signing_out" | "handing_off" | "done" | "error";

type AccountChoice = {
  id: string;
  email: string;
  extensionId: string;
  requestId: string | null;
  next: string;
};

type ChromeRuntimeLike = {
  sendMessage: (
    extensionId: string,
    message: unknown,
    responseCallback?: (response: unknown) => void,
  ) => void;
  lastError?: { message?: string };
};

function getChromeRuntime(): ChromeRuntimeLike | null {
  const chromeApi = (globalThis as { chrome?: { runtime?: ChromeRuntimeLike } }).chrome;
  return chromeApi?.runtime ?? null;
}

function isExtensionId(value: string | null): value is string {
  return typeof value === "string" && /^[a-p]{32}$/.test(value);
}

function sendExtensionMessage(
  extensionId: string,
  message: unknown,
): Promise<{ ok?: boolean; error?: string }> {
  const runtime = getChromeRuntime();
  if (!runtime?.sendMessage) {
    return Promise.reject(
      new Error(
        "Chrome extension messaging is unavailable. Reload the unpacked extension and try again.",
      ),
    );
  }

  return new Promise((resolve, reject) => {
    runtime.sendMessage(extensionId, message, (response: unknown) => {
      if (runtime.lastError?.message) {
        reject(new Error(runtime.lastError.message));
        return;
      }
      resolve((response as { ok?: boolean; error?: string } | undefined) ?? {});
    });
  });
}

function closeQuietly(): void {
  try {
    window.close();
  } catch {
    // Tab close can be blocked by the browser.
  }
}

function isExpiredRequest(error: string): boolean {
  return error === "This extension sign-in request has expired." ||
    error === "This sign-in request has expired. Open the extension and try again.";
}

async function handOffSession(
  extensionId: string,
  requestId: string | null,
  accountId: string | undefined,
  isCancelled: () => boolean,
): Promise<void> {
  const accessToken = await getAccessJwt();
  if (isCancelled()) return;

  if (accountId) {
    const payload = JSON.parse(atob(accessToken.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as { sub?: unknown };
    if (payload.sub !== accountId) {
      throw new Error("Your Contexo account changed. Try again to choose an account.");
    }
  }

  const result = await sendExtensionMessage(extensionId, { type: "EXTENSION_AUTH", requestId, accessToken });
  if (!result.ok) {
    throw new Error(result.error || "Extension rejected the sign-in handoff.");
  }
}

export default function ExtensionAuthPage() {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("loading");
  const [error, setError] = useState<string | null>(null);
  const [extensionId, setExtensionId] = useState<string | null>(null);
  const [silent, setSilent] = useState(false);
  const [accountChoice, setAccountChoice] = useState<AccountChoice | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const rawId = params.get("extension_id");
    const requestId = params.get("request_id");
    const isSilent = params.get("silent") === "1";
    const signingOut = params.get("sign_out") === "1";
    setSilent(isSilent);

    if (!isExtensionId(rawId)) {
      setPhase("error");
      setError("Open Sign in from the Contexo extension popup.");
      return;
    }
    const id = rawId;
    setExtensionId(id);

    let cancelled = false;

    async function run(): Promise<void> {
      try {
        if (signingOut) {
          await Promise.resolve();
          if (cancelled) return;
          setPhase("signing_out");
          const result = await sendExtensionMessage(id, { type: "EXTENSION_CONFIRM_SIGN_OUT", requestId });
          if (!result.ok) throw new Error(result.error || "Could not confirm extension sign-out.");
          await signOutDashboard();
          window.location.replace("/auth/sign-in");
          return;
        }
        const { data } = await authClient.getSession();
        if (cancelled) return;

        const next = `/auth/extension?extension_id=${encodeURIComponent(id)}${requestId ? `&request_id=${encodeURIComponent(requestId)}` : ""}`;
        if (!data?.session) {
          if (isSilent) {
            try {
              await sendExtensionMessage(id, {
                type: "EXTENSION_AUTH_FAILED",
                requestId,
                error: "No Contexo web session available for silent refresh.",
              });
            } catch {
              // Waiter falls back to timeout. Local extension session is kept.
            }
            setPhase("error");
            setError("No web session for silent extension refresh.");
            closeQuietly();
            return;
          }

          setPhase("signing_in");
          router.replace(`/auth/sign-in?next=${encodeURIComponent(next)}`);
          return;
        }

        if (!isSilent && data.user.emailVerified === false) {
          setPhase("signing_in");
          router.replace(verifyEmailPath(next));
          return;
        }

        if (!isSilent) {
          setAccountChoice({ id: data.user.id, email: data.user.email, extensionId: id, requestId, next });
          setPhase("choosing_account");
          return;
        }

        setPhase("handing_off");
        await handOffSession(id, requestId, undefined, () => cancelled);

        if (!cancelled) {
          setPhase("done");
          if (isSilent) {
            closeQuietly();
          }
        }
      } catch (err) {
        if (!cancelled) {
          if (isSilent) {
            try {
              await sendExtensionMessage(id, {
                type: "EXTENSION_AUTH_FAILED",
                requestId,
                error: err instanceof Error ? err.message : "Extension sign-in failed.",
              });
            } catch {
              // Waiter falls back to timeout.
            }
            closeQuietly();
          }
          setPhase("error");
          setError(err instanceof Error ? err.message : "Extension sign-in failed.");
        }
      }
    }

    void run();
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function continueAs(account: AccountChoice): Promise<void> {
    setPhase("handing_off");
    try {
      await handOffSession(account.extensionId, account.requestId, account.id, () => false);
      setPhase("done");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extension sign-in failed.");
      setPhase("error");
    }
  }

  if (silent && (phase === "loading" || phase === "handing_off" || phase === "done")) {
    return (
      <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center px-6 py-12">
        <p className="text-sm text-muted">Refreshing Contexo extension session…</p>
      </div>
    );
  }

  return (
    <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center px-6 py-12">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">
        {phase === "signing_out" ? "Signing out of Contexo…" : "Extension sign-in"}
      </h1>

      {phase === "choosing_account" && accountChoice ? (
        <div className="mt-4 flex flex-col gap-3">
          <p className="text-sm text-muted">Choose which Contexo account the extension will save to.</p>
          <button
            type="button"
            className="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink transition hover:opacity-90"
            onClick={() => void continueAs(accountChoice)}
          >
            Continue as {accountChoice.email}
          </button>
          <Link
            className="rounded-full border border-border bg-surface px-4 py-2.5 text-center text-sm font-semibold text-foreground transition hover:bg-accent-soft"
            href={`/auth/sign-in?choose_account=1&next=${encodeURIComponent(accountChoice.next)}`}
          >
            Use another account
          </Link>
        </div>
      ) : null}

      {phase === "loading" || phase === "signing_in" || phase === "handing_off" ? (
        <p className="mt-4 text-sm text-muted">
          {phase === "handing_off"
            ? "Connecting the Contexo extension…"
            : "Preparing Contexo sign-in…"}
        </p>
      ) : null}

      {phase === "done" ? (
        <div className="mt-4 space-y-4">
          <p className="text-sm text-muted">
            You&apos;re signed in. The extension is connected
            {extensionId ? " and ready to save" : ""}.
          </p>
          <Link
            href="/recents"
            className="inline-flex rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink transition hover:opacity-90"
          >
            Open dashboard
          </Link>
          <p className="text-xs text-muted">You can close this tab and return to the extension popup.</p>
        </div>
      ) : null}

      {phase === "error" && error ? (
        <div className="mt-4 space-y-3">
          <p className="text-sm text-[var(--danger)]" role="alert">
            {error}
          </p>
          {!silent && isExpiredRequest(error) ? (
            <p className="text-sm text-muted">
              Close this tab and choose Sign in or Reconnect in the Contexo extension popup.
              If you already verified your email, continue with the same account.
            </p>
          ) : null}
          {!silent && !isExpiredRequest(error) ? (
            <button
              type="button"
              className="rounded-full border border-border bg-surface px-4 py-2.5 text-sm font-semibold text-foreground transition hover:bg-accent-soft"
              onClick={() => window.location.reload()}
            >
              Try again
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
