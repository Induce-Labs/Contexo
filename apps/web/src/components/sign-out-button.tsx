"use client";

import { useFormStatus } from "react-dom";

import { signOutAction } from "@/components/sign-out-action";
import { clearAccessJwt } from "@/lib/auth/access-token";

function SignOutSubmitButton() {
  const { pending } = useFormStatus();

  return (
    <button
      type="submit"
      disabled={pending}
      className="w-full rounded-xl px-3 py-2 text-left text-sm font-medium text-muted-strong hover:bg-accent-soft hover:text-foreground disabled:opacity-60"
    >
      {pending ? "Signing out…" : "Sign out"}
    </button>
  );
}

export function SignOutButton() {
  return (
    <form action={signOutAction} onSubmit={clearAccessJwt}>
      <SignOutSubmitButton />
    </form>
  );
}
