"use client";

import { useActionState } from "react";

import { signOutDashboard } from "@/lib/auth/sign-out";

export function SignOutButton() {
  const [error, action, pending] = useActionState(async () => {
    try {
      await signOutDashboard();
      window.location.replace("/auth/sign-in");
      return null;
    } catch {
      return "Could not sign out. Please try again.";
    }
  }, null as string | null);
  return (
    <form action={action}>
      <button
        type="submit"
        role="menuitem"
        disabled={pending}
        className="w-full rounded-xl px-3 py-2 text-left text-sm font-medium text-muted-strong hover:bg-accent-soft hover:text-foreground disabled:opacity-60"
      >
        {pending ? "Signing out…" : "Sign out"}
      </button>
      {error ? <p role="alert" className="px-3 text-xs text-[var(--danger)]">{error}</p> : null}
    </form>
  );
}
