"use client";

import { useEffect } from "react";

import { authClient } from "@/lib/auth/client";
import { consumeDashboardSignIn, getExtensionAccountToken, isExtensionId, sendExtensionMessage } from "@/lib/auth/extension-bridge";
import { safeInternalPath } from "@/lib/auth/redirects";

export default function DashboardSignedInPage() {
  useEffect(() => {
    let cancelled = false;
    const next = safeInternalPath(new URLSearchParams(window.location.search).get("next"));

    async function finish() {
      // Always fetch the session first: it exchanges Neon's OAuth verifier in the URL for the session cookie.
      const { data } = await authClient.getSession();
      if (cancelled || !consumeDashboardSignIn()) return;
      // Give the unpacked extension's document-idle script time to register.
      const root = document.documentElement;
      for (let attempt = 0; attempt < 5 && !root.dataset.contexoExtensionId; attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 100));
        if (cancelled) return;
      }
      const id = root.dataset.contexoExtensionId;
      if (!isExtensionId(id)) return;
      if (!data?.session || !data.user.emailVerified || cancelled) return;
      const accessToken = await getExtensionAccountToken(data.user.id);
      if (!cancelled) await sendExtensionMessage(id, { type: "EXTENSION_DASHBOARD_AUTH", accessToken });
    }

    void finish().catch(() => undefined).finally(() => {
      if (!cancelled) window.location.replace(next.startsWith("/auth/") ? "/recents" : next);
    });
    return () => { cancelled = true; };
  }, []);

  return <p className="mx-auto max-w-md px-6 py-12 text-sm text-muted">Opening your Contexo dashboard…</p>;
}
