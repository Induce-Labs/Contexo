"use client";

import Link from "next/link";
import { Suspense } from "react";

import { LogoMark } from "@/components/icons";
import { SidebarNav, SidebarNavFallback } from "@/components/sidebar-nav";

export function Sidebar() {
  return (
    <aside className="flex h-full w-[220px] shrink-0 flex-col bg-sidebar">
      <div className="px-5 pb-8 pt-6">
        <Link href="/categories" className="flex items-center gap-2.5 text-foreground">
          <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#E6E0FB] text-foreground">
            <LogoMark className="h-4 w-4" />
          </span>
          <span className="text-[15px] font-semibold tracking-[0.04em]">CONTEXO</span>
        </Link>
      </div>
      <Suspense fallback={<SidebarNavFallback />}>
        <SidebarNav />
      </Suspense>
    </aside>
  );
}
