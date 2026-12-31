"use client";

import Image from "next/image";
import Link from "next/link";
import { Suspense } from "react";

import { SidebarNav, SidebarNavFallback } from "@/components/sidebar-nav";

export function Sidebar() {
  return (
    <aside className="flex h-full w-full flex-col">
      <div className="px-5 pb-7 pt-5">
        <Link href="/recents" className="flex items-center gap-2.5 text-foreground">
          <Image
            src="/logo-mark.png"
            alt="Contexo"
            width={30}
            height={30}
            className="h-[30px] w-[30px] object-contain"
            priority
          />
          <span className="text-[15px] font-bold tracking-[0.04em]">CONTEXO</span>
        </Link>
      </div>
      <Suspense fallback={<SidebarNavFallback />}>
        <SidebarNav />
      </Suspense>
    </aside>
  );
}
