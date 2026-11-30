"use client";

import { useState } from "react";

import { LogoMark } from "@/components/icons";
import { Sidebar } from "@/components/sidebar";

export function MobileNav() {
  const [open, setOpen] = useState(false);

  return (
    <>
      <div className="mb-4 flex items-center gap-3 md:hidden">
        <button
          type="button"
          className="rounded-full border border-border bg-surface px-3.5 py-2 text-sm font-medium text-foreground"
          onClick={() => setOpen(true)}
        >
          Menu
        </button>
        <span className="flex items-center gap-2 text-sm font-semibold tracking-[0.04em]">
          <LogoMark className="h-4 w-4" />
          CONTEXO
        </span>
      </div>

      {open ? (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <button
            type="button"
            className="absolute inset-0 bg-black/30"
            aria-label="Close navigation"
            onClick={() => setOpen(false)}
          />
          <div className="relative z-10 h-full overflow-hidden rounded-r-[24px] bg-sidebar shadow-lg">
            <Sidebar />
            <button
              type="button"
              className="mx-4 mb-4 rounded-full border border-border px-3 py-2 text-sm"
              onClick={() => setOpen(false)}
            >
              Close
            </button>
          </div>
        </div>
      ) : null}
    </>
  );
}
