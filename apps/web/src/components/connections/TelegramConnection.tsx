"use client";

import { useCallback, useEffect, useState } from "react";

import { ConnectionCard, TelegramLogo } from "@/components/connections/ConnectionCard";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Status = { configured: boolean; connected: boolean; connection_id: string | null; display_name: string | null; bot_username: string | null };

export function TelegramConnection() {
  const [status, setStatus] = useState<Status | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const refresh = useCallback(async () => {
    try {
      const next = await apiGet<Status>("/connections/telegram/status", { accessToken: await getAccessJwt() });
      setStatus(next);
      if (next.connected) setWaiting(false);
    } catch (error) {
      setMessage(error instanceof Error ? `Could not load Telegram: ${error.message}` : "Could not load Telegram.");
    }
  }, []);

  useEffect(() => { void Promise.resolve().then(refresh); }, [refresh]);

  // While the user finishes linking in Telegram, check for the connection every few seconds (link lasts 15 minutes).
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, 3000);
    const stop = window.setTimeout(() => setWaiting(false), 15 * 60_000);
    return () => { window.clearInterval(timer); window.clearTimeout(stop); };
  }, [waiting, refresh]);

  async function connect() {
    setBusy(true); setMessage("");
    try {
      const { link } = await apiPost<{ link: string }>("/connections/telegram/link", {}, { accessToken: await getAccessJwt() });
      window.open(link, "_blank", "noopener,noreferrer");
      setWaiting(true);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not start Telegram linking.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    if (!status?.connection_id || !window.confirm("Disconnect Telegram? Items you already added stay in Contexo; messages waiting for a Space are deleted.")) return;
    setBusy(true); setMessage("");
    try {
      await apiPost(`/connections/${status.connection_id}/disconnect`, {}, { accessToken: await getAccessJwt() });
      await refresh();
      setMessage("Telegram disconnected. Items you already added were kept.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not disconnect Telegram.");
    } finally {
      setBusy(false);
    }
  }

  const label = !status ? "Loading…" : !status.configured ? "Unavailable" : status.connected ? "Connected" : waiting ? "Waiting for Telegram…" : "Not connected";

  return (
    <ConnectionCard tone="telegram" logo={<TelegramLogo className="h-full w-full" />}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2.5 font-display text-xl font-bold"><TelegramLogo className="h-6 w-6" />Telegram</h2>
        <span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-muted">{label}</span>
      </div>
      <p className="mt-3 text-sm text-muted">
        {status?.connected
          ? `Connected as ${status.display_name ?? "your Telegram account"}. Send messages to @${status.bot_username}, then pick a Space for each one in Telegram.`
          : "Send texts and links to the Contexo bot. Nothing is added until you choose a Space and confirm for that message."}
      </p>
      {status?.configured && !status.connected && (
        <button type="button" disabled={busy} onClick={() => void connect()} className="mt-5 self-start rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">
          {busy ? "Opening…" : waiting ? "Open Telegram again" : "Connect Telegram"}
        </button>
      )}
      {waiting && !status?.connected && <p className="mt-3 text-xs text-muted">Tap <b>Start</b> in the Telegram chat that opened. This page updates once you&rsquo;re connected.</p>}
      {status?.connected && (
        <div className="mt-auto pt-6">
          <button type="button" disabled={busy} onClick={() => void disconnect()} className="inline-flex items-center rounded-full border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[color-mix(in_srgb,var(--danger)_10%,transparent)] px-3.5 py-1.5 text-xs font-semibold text-[var(--danger)] transition-colors hover:bg-[color-mix(in_srgb,var(--danger)_18%,transparent)] disabled:opacity-50">Disconnect Telegram</button>
        </div>
      )}
      {message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}
    </ConnectionCard>
  );
}
