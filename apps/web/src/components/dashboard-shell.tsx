import { Suspense } from "react";

import { DashboardHeader } from "@/components/dashboard-header";
import { MobileNav } from "@/components/mobile-nav";
import { Sidebar } from "@/components/sidebar";
import { ImportJobs } from "@/components/connections/ImportJobs";

export function DashboardShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid h-dvh min-h-0 grid-cols-1 overflow-hidden md:grid-cols-[232px_minmax(0,1fr)]">
      <div className="hidden h-full min-h-0 border-r border-border bg-sidebar backdrop-blur-xl md:block">
        <Sidebar />
      </div>

      <div className="flex min-h-0 min-w-0 flex-col overflow-hidden">
        <MobileNav />
        <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-8 pt-5 md:px-8 md:pt-6">
          <Suspense fallback={<div className="h-12 w-full rounded-full border border-border bg-surface" />}>
            <DashboardHeader />
          </Suspense>
          <main className="flex-1">
            <Suspense fallback={<div className="text-sm text-muted">Loading…</div>}>
              {children}
            </Suspense>
          </main>
          <ImportJobs />
        </div>
      </div>
    </div>
  );
}
