import { Suspense } from "react";

import { DashboardHeader } from "@/components/dashboard-header";
import { MobileNav } from "@/components/mobile-nav";
import { Sidebar } from "@/components/sidebar";

export function DashboardShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex h-dvh min-h-0 flex-1 overflow-hidden bg-sidebar">
      <div className="hidden h-full border-r border-border md:flex">
        <Sidebar />
      </div>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background">
        <MobileNav />
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-8 pt-5 md:px-8 md:pt-6">
          <DashboardHeader />
          <main className="flex-1">
            <Suspense fallback={<div className="text-sm text-muted">Loading…</div>}>
              {children}
            </Suspense>
          </main>
        </div>
      </div>
    </div>
  );
}
