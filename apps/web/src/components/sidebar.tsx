"use client";

import Image from "next/image";
import Link from "next/link";
import { Suspense } from "react";

import { SidebarNav, SidebarNavFallback } from "@/components/sidebar-nav";

export function Sidebar() {
  return (
    <aside className="flex h-full w-[220px] shrink-0 flex-col bg-sidebar">
      <div className="px-5 pb-8 pt-6">
        <Link href="/categories" className="flex items-center gap-2.5 text-foreground">
          <Image
            src="/logo-mark.png"
            alt="Contexo"
            width={32}
            height={32}
            className="h-8 w-8 object-contain"
            priority
          />
          <span className="text-[15px] font-semibold tracking-[0.04em]">CONTEXO</span>
        </Link>
      </div>
      <Suspense fallback={<SidebarNavFallback />}>
        <SidebarNav />
      </Suspense>
    </aside>
  );
}
