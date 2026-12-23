"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { GoogleDriveFiles } from "@/components/connections/GoogleDriveFiles";
import { NotionConnection } from "@/components/connections/NotionConnection";
import { TelegramConnection } from "@/components/connections/TelegramConnection";
import { ConnectionCard, DriveLogo } from "@/components/connections/ConnectionCard";

type Status = { connected: boolean; needs_reauthorization: boolean; direct?: boolean; connection_id?: string; folder_access?: boolean };

let lastGoogleStatus: Status | null = null;

export default function ConnectionsPage() {
  const [busy, setBusy] = useState(false);
  const [verifying, setVerifying] = useState(!lastGoogleStatus);
  const [loading, setLoading] = useState(!lastGoogleStatus);
  const [status, setStatus] = useState<Status | null>(lastGoogleStatus);
  const [message, setMessage] = useState("");
  const refresh = useCallback(async () => {
    if (!lastGoogleStatus) setVerifying(true);
    try { const next = await apiGet<Status>("/connections/google-drive/status", { accessToken: await getAccessJwt() }); lastGoogleStatus = next; setStatus(next); setMessage(current => current.startsWith("Could not verify Google Drive") ? "" : current); }
    catch (error) { setMessage(error instanceof Error ? `Could not verify Google Drive: ${error.message}` : "Could not verify Google Drive."); }
    finally { setLoading(false); setVerifying(false); }
  }, []);
  useEffect(() => { if (window.opener && new URLSearchParams(window.location.search).get("notion_popup") === "1") { window.opener.postMessage({ type: "contexo-notion-auth", result: new URLSearchParams(window.location.search).get("provider_result") }, window.location.origin); window.close(); return; } void Promise.resolve().then(refresh); const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, 60000); return () => window.clearInterval(timer); }, [refresh]);
  async function connectGoogleDrive() {
    setBusy(true); setMessage("");
    try {
      const accessToken = await getAccessJwt();
      const result = await apiPost<{ connect_link: string }>("/connections/google-drive/connect-session", {}, { accessToken });
      window.location.assign(result.connect_link);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not start Google Drive authorization."); setBusy(false); }
  }
  async function disconnectGoogleDrive() {
    if (!status?.connection_id || !window.confirm("Disconnect Google Drive? Your imported content will be kept.")) return;
    setBusy(true); setMessage("");
    try { await apiPost(`/connections/${status.connection_id}/disconnect`, {}, { accessToken: await getAccessJwt() }); await refresh(); setMessage("Google Drive disconnected. Your imported content was kept."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not disconnect Google Drive."); }
    finally { setBusy(false); }
  }
  return <div className="w-full"><header className="mb-8"><h1 className="text-[40px] font-bold leading-none text-foreground">Connections</h1><p className="mt-3 text-sm text-muted">Connect your cloud storage accounts to Contexo.</p></header>{message && <p role="alert" className="mb-5 rounded-2xl border border-border bg-surface px-4 py-3 text-sm text-foreground">{message}</p>}<div className="grid grid-cols-1 items-stretch gap-6 md:grid-cols-2"><div className="h-full min-w-0"><ConnectionCard tone="drive" logo={<DriveLogo className="h-full w-full" />}><div className="flex items-center justify-between gap-3"><h2 className="flex items-center gap-2.5 font-display text-xl font-bold"><DriveLogo className="h-6 w-6" />Google Drive</h2><span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-muted">{loading ? "Loading…" : verifying ? "Verifying…" : status?.needs_reauthorization ? "Needs attention" : status?.connected ? "Connected" : status ? "Not connected" : "Unavailable"}</span></div><p className="mt-3 text-sm text-muted">{verifying ? "Verifying your Google Drive connection." : status?.connected ? "Your Google Drive account is connected." : "Authorize your account to start connecting Google Drive."}</p>{!loading && status && (!status.connected || status.needs_reauthorization) && <button type="button" disabled={busy} onClick={() => void connectGoogleDrive()} className="mt-5 rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Opening…" : status.needs_reauthorization ? "Reconnect Google Drive" : "Connect Google Drive"}</button>}{status?.connected && status.folder_access === false && <div className="mt-4 rounded-2xl border border-border bg-surface p-4 text-sm"><p>Folder imports require read access to your Google Drive files.</p><button type="button" disabled={busy} onClick={() => void connectGoogleDrive()} className="mt-3 underline disabled:opacity-50">Reconnect Google Drive to allow folder imports</button></div>}{status?.connected && !status.needs_reauthorization && <GoogleDriveFiles verifying={verifying} />}{status?.connected && status.direct && status.connection_id && <div className="mt-auto pt-6"><button type="button" disabled={busy} onClick={() => void disconnectGoogleDrive()} className="inline-flex items-center rounded-full border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[color-mix(in_srgb,var(--danger)_10%,transparent)] px-3.5 py-1.5 text-xs font-semibold text-[var(--danger)] transition-colors hover:bg-[color-mix(in_srgb,var(--danger)_18%,transparent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--danger)] focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:opacity-50">Disconnect Google Drive</button></div>}</ConnectionCard></div><NotionConnection /><div className="h-full min-w-0"><TelegramConnection /></div></div></div>;
}
