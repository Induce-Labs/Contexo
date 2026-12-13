"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { OneDriveFiles } from "@/components/connections/OneDriveFiles";

type Status = { connected: boolean; needs_reauthorization: boolean; direct?: boolean; connection_id?: string };

let lastOneDriveStatus: Status | null = null;

export function OneDriveConnection() {
  const [status, setStatus] = useState<Status | null>(lastOneDriveStatus);
  const [loading, setLoading] = useState(!lastOneDriveStatus);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const refresh = useCallback(async () => {
    try { const next = await apiGet<Status>("/connections/onedrive/status", { accessToken: await getAccessJwt() }); lastOneDriveStatus = next; setStatus(next); setMessage(""); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not check OneDrive."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void Promise.resolve().then(refresh); const onFocus = () => void refresh(); window.addEventListener("focus", onFocus); return () => window.removeEventListener("focus", onFocus); }, [refresh]);
  async function connect() {
    setBusy(true); setMessage("");
    try {
      const result = await apiPost<{connect_link: string}>("/connections/onedrive/connect-session", {}, { accessToken: await getAccessJwt() });
      window.location.assign(result.connect_link);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not connect OneDrive."); setBusy(false); }
  }
  async function disconnect() {
    if (!status?.connection_id || !window.confirm("Disconnect OneDrive? Your imported content will be kept.")) return;
    setBusy(true); setMessage("");
    try { await apiPost(`/connections/${status.connection_id}/disconnect`, {}, { accessToken: await getAccessJwt() }); await refresh(); setMessage("OneDrive disconnected. Your imported content was kept."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not disconnect OneDrive."); }
    finally { setBusy(false); }
  }
  return <section className="min-w-0 rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]"><div className="flex items-center justify-between gap-3"><h2 className="text-base font-semibold">OneDrive</h2><span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-muted">{loading ? "Checking…" : status?.needs_reauthorization ? "Needs attention" : status?.connected ? "Connected" : status ? "Not connected" : "Unavailable"}</span></div><p className="mt-3 text-sm text-muted">{status?.connected ? "Your OneDrive account is connected." : "Authorize your Microsoft account to connect OneDrive."}</p>{message && <p role="alert" className="mt-3 text-sm text-muted">{message}</p>}{!loading && status && (!status.connected || status.needs_reauthorization) && <button type="button" disabled={busy} onClick={() => void connect()} className="mt-5 rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Opening…" : status.needs_reauthorization ? "Reconnect OneDrive" : "Connect OneDrive"}</button>}{status?.connected && status.direct && status.connection_id && <button type="button" disabled={busy} onClick={() => void disconnect()} className="mt-4 block text-sm underline disabled:opacity-50">Disconnect OneDrive</button>}{status?.connected && !status.needs_reauthorization && <OneDriveFiles />}</section>;
}
