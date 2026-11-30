"use client";

import { useState } from "react";

import Image from "next/image";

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
          <Image
            src="/logo-mark.png"
            alt="Contexo"
            width={20}
            height={20}
            className="h-5 w-5 object-contain"
          />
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
