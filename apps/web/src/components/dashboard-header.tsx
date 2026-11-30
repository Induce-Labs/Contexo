"use client";

import { useEffect, useRef, useState } from "react";

import { BellIcon, MoonIcon, SearchIcon } from "@/components/icons";
import { SignOutButton } from "@/components/sign-out-button";

export function DashboardHeader() {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onPointerDown(event: PointerEvent) {
      if (!menuRef.current?.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, []);

  return (
    <header className="flex items-center gap-4 px-2 pb-6 pt-1 md:px-0">
      <label className="relative flex min-w-0 flex-1 items-center">
        <span className="pointer-events-none absolute left-4 text-muted">
          <SearchIcon className="h-4 w-4" />
        </span>
        <input
          type="search"
          placeholder="Search or type a command"
          className="h-12 w-full rounded-full border border-border bg-surface pl-11 pr-16 text-sm text-foreground outline-none placeholder:text-muted focus:border-foreground/20"
        />
        <kbd className="pointer-events-none absolute right-4 hidden rounded-md border border-border bg-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-muted sm:inline">
          ⌘ F
        </kbd>
      </label>

      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          className="flex h-11 w-11 items-center justify-center rounded-full border border-border bg-surface text-foreground"
          aria-label="Toggle theme"
        >
          <MoonIcon className="h-4 w-4" />
        </button>
        <button
          type="button"
          className="relative flex h-11 w-11 items-center justify-center rounded-full border border-border bg-surface text-foreground"
          aria-label="Notifications"
        >
          <BellIcon className="h-4 w-4" />
          <span className="absolute right-3 top-3 h-2 w-2 rounded-full bg-red-500" />
        </button>

        <div className="relative" ref={menuRef}>
          <button
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            className="flex h-11 w-11 items-center justify-center overflow-hidden rounded-full border border-border bg-[#f0ebe3]"
            aria-label="Account menu"
            aria-expanded={menuOpen}
          >
            <svg viewBox="0 0 40 40" className="h-full w-full" aria-hidden>
              <circle cx="20" cy="20" fill="#f0ebe3" r="20" />
              <circle cx="20" cy="15" fill="#c4a484" r="6" />
              <path
                d="M8 34c1.5-7 6-11 12-11s10.5 4 12 11"
                fill="#1f1f1f"
              />
              <path
                d="M12 14c1.5-3 4-5 8-5s6.5 2 8 5"
                fill="#1a1a1a"
              />
            </svg>
          </button>
          {menuOpen ? (
            <div className="absolute right-0 z-20 mt-2 w-40 rounded-2xl border border-border bg-surface p-2 shadow-lg">
              <SignOutButton />
            </div>
          ) : null}
        </div>
      </div>
    </header>
  );
}
