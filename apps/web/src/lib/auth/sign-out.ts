"use client";

import { signOutAction } from "@/components/sign-out-action";
import { clearAccessJwt } from "@/lib/auth/access-token";

export const dashboardSignOutEvent = "contexo-dashboard-signed-out";

export async function signOutDashboard(): Promise<void> {
  await signOutAction();
  clearAccessJwt();
  window.dispatchEvent(new Event(dashboardSignOutEvent));
  try {
    window.localStorage.setItem(dashboardSignOutEvent, crypto.randomUUID());
  } catch {
    // The server session is already cleared if browser storage is disabled.
  }
}
