"use client";

import { useCallback, useEffect, useState } from "react";

import { ConnectionCard, TelegramLogo } from "@/components/connections/ConnectionCard";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Status = { configured: boolean; connected: boolean; connection_id: string | null; display_name: string | null; bot_username: string | null };

/** The server returns a t.me link; only its one-time code is used, sent to the bot by hand (nothing is opened). */
function startCommand(link: string) {
  return `/start ${new URL(link).searchParams.get("start") ?? ""}`;
}

export function TelegramConnection() {
  const [status, setStatus] = useState<Status | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [link, setLink] = useState("");
  const [copied, setCopied] = useState(false);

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
      const { link: next } = await apiPost<{ link: string }>("/connections/telegram/link", {}, { accessToken: await getAccessJwt() });
      setLink(next); setCopied(false);
      setWaiting(true);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not get a Telegram code.");
    } finally {
      setBusy(false);
    }
  }

  async function copyLink() {
    try { await navigator.clipboard.writeText(startCommand(link)); setCopied(true); }
    catch { setMessage("Couldn’t copy. Select the command and copy it instead."); }
  }

  async function disconnect() {
    if (!status?.connection_id || !window.confirm("Disconnect Telegram? Items you already saved stay in Contexo; messages you haven’t saved are deleted.")) return;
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
        <h2 className="flex items-center gap-2.5 text-[17px] font-semibold tracking-[-0.015em]"><TelegramLogo className="h-6 w-6" />Telegram</h2>
        <span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-muted">{label}</span>
      </div>
      <p className="mt-3 text-sm text-muted">
        {status?.connected
          ? `Connected as ${status.display_name ?? "your Telegram account"}. Send messages to @${status.bot_username}, then save each one or add it to a Collection in Telegram.`
          : "Send texts, links, photos and files to the Contexo bot. Nothing is saved until you tap a button for that message."}
      </p>
      {status?.configured && !status.connected && (
        <button type="button" disabled={busy} onClick={() => void connect()} className="mt-5 self-start rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink disabled:opacity-50">
          {busy ? "Getting code…" : waiting ? "Get a new link" : "Connect Telegram"}
        </button>
      )}
      {waiting && !status?.connected && link && (
        <div className="mt-4 rounded-2xl border border-border bg-background/40 p-3 text-xs text-muted">
          <p className="font-semibold text-foreground">Connect in the Telegram app</p>
          <ol className="mt-2 list-decimal space-y-1.5 pl-5">
            <li>Open Telegram on your phone or computer.</li>
            <li>Search for <b>@{status?.bot_username}</b> and open the chat.</li>
            <li>Send this message:</li>
          </ol>
          <p className="mt-2 break-all rounded-xl border border-border p-2 font-mono text-[11px]">{startCommand(link)}</p>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <button type="button" onClick={() => void copyLink()} className="rounded-full border border-border px-3 py-1 font-semibold text-foreground">{copied ? "Copied" : "Copy message"}</button>
            <span className="text-[11px]">Works once, for 15 minutes.</span>
          </div>
        </div>
      )}
      {status?.connected && (
        <div className="mt-4">
          <button type="button" disabled={busy} onClick={() => void disconnect()} className="inline-flex items-center rounded-full border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[color-mix(in_srgb,var(--danger)_10%,transparent)] px-3.5 py-1.5 text-xs font-semibold text-[var(--danger)] transition-colors hover:bg-[color-mix(in_srgb,var(--danger)_18%,transparent)] disabled:opacity-50">Disconnect Telegram</button>
        </div>
      )}
      {message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}
    </ConnectionCard>
  );
}
