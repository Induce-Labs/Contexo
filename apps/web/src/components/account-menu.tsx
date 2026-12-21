"use client";

import { useEffect, useRef, useState } from "react";

import { SignOutButton } from "@/components/sign-out-button";
import { clearAccessJwt } from "@/lib/auth/access-token";
import { authClient } from "@/lib/auth/client";
import { dashboardSignOutEvent } from "@/lib/auth/sign-out";

type Account = {
  name: string | null;
  email: string | null;
};

function initialFor(account: Account | null): string {
  const source = account?.name?.trim() || account?.email?.trim() || "";
  const letter = source.replace(/^@/, "").charAt(0);
  return letter ? letter.toUpperCase() : "C";
}

export function AccountMenu() {
  const [open, setOpen] = useState(false);
  const [account, setAccount] = useState<Account | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    function onStorage(event: StorageEvent) {
      if (event.key !== dashboardSignOutEvent) return;
      clearAccessJwt();
      window.location.replace("/auth/sign-in");
    }
    window.addEventListener("storage", onStorage);
    authClient
      .getSession()
      .then(({ data, error }) => {
        if (cancelled) {
          return;
        }
        if (error) {
          setSessionError(error.message || "Could not load your Contexo account.");
          return;
        }
        const user = data?.user;
        setAccount({
          name: typeof user?.name === "string" ? user.name : null,
          email: typeof user?.email === "string" ? user.email : null,
        });
      })
      .catch((error: unknown) => {
        if (cancelled) {
          return;
        }
        setSessionError(error instanceof Error ? error.message : "Could not load your Contexo account.");
      });
    return () => {
      cancelled = true;
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  useEffect(() => {
    function onPointerDown(event: PointerEvent) {
      if (!menuRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const label = account?.name?.trim() || account?.email?.trim() || "My profile";

  return (
    <div className="relative" ref={menuRef}>
      <button
        type="button"
        onClick={() => setOpen((current) => !current)}
        className="flex h-11 max-w-[14rem] items-center gap-2 rounded-full border border-border bg-surface py-1 pl-1 pr-3 text-foreground"
        aria-label="My profile"
        aria-expanded={open}
        aria-haspopup="menu"
      >
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent text-sm font-semibold text-[#111111]">
          {initialFor(account)}
        </span>
        <span className="hidden min-w-0 truncate text-sm font-medium sm:block">{label}</span>
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 z-20 mt-2 w-64 rounded-2xl border border-border bg-surface p-2 shadow-lg"
        >
          <div className="px-3 py-2">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">My profile</p>
            <p className="mt-1 truncate text-sm font-semibold text-foreground">{label}</p>
            {account?.email ? (
              <p className="truncate text-xs text-muted">{account.email}</p>
            ) : null}
            {sessionError ? (
              <p className="mt-2 text-xs text-red-600">{sessionError}</p>
            ) : null}
          </div>
          <div className="my-1 h-px bg-border" />
          <SignOutButton />
        </div>
      ) : null}
    </div>
  );
}
