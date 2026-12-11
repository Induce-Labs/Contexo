"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, ConnectedAccountResponse, disconnectProvider, fetchConnections, startProviderOAuth } from "@/lib/api";
import { CONNECTION_PROVIDERS } from "@/lib/connections";
import { getAccessJwt } from "@/lib/auth/access-token";
import { ResourceSelectionManager } from "@/components/connections/ResourceSelectionManager";

const API_PROVIDER: Record<string, string> = { google_drive: "google_drive", onedrive: "onedrive" };

export default function ConnectionsPage() {
  const [accounts, setAccounts] = useState<ConnectedAccountResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [managing, setManaging] = useState<string | null>(null);

  const refresh = useCallback(async (openGoogleManager = false) => {
    try {
      const token = await getAccessJwt();
      const result = await fetchConnections(token);
      setAccounts(result.items);
      if (openGoogleManager) {
        const google = result.items.find((item) => item.provider === "google_drive" && item.status !== "disconnected");
        if (google) setManaging(google.id);
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not load connections.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const result = params.get("provider_result");
    if (result) window.history.replaceState({}, "", window.location.pathname);
    const reason = params.get("reason");
    const timer = window.setTimeout(() => {
      if (result === "connected") setMessage("Your provider account is connected.");
      else if (result === "files_selected") setMessage("Your Google Drive files were added to the sync selection.");
      else if (result === "selection_empty") setMessage("No files were selected. You can choose files any time.");
      else if (result === "error") setMessage(reason === "account_conflict"
        ? "Another account is already connected for this provider. Disconnect it before connecting a different account."
        : reason === "authorization_denied"
          ? "Authorization was cancelled. You can try connecting again when ready."
          : "We could not connect that account. Please try again.");
      void refresh(result === "files_selected" || result === "selection_empty");
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  async function connect(provider: string) {
    setBusy(provider);
    setMessage("");
    try {
      const token = await getAccessJwt();
      const { authorization_url } = await startProviderOAuth(token, provider);
      window.location.assign(authorization_url);
    } catch (error) {
      const detail = error instanceof ApiError && ["provider_not_configured", "provider_storage_not_configured"].includes(error.code)
        ? "Provider OAuth credentials or encrypted token storage are not configured on the API yet."
        : error instanceof Error ? error.message : "Could not start provider authorization.";
      setMessage(detail);
      setBusy(null);
    }
  }

  async function disconnect(account: ConnectedAccountResponse) {
    if (!window.confirm("Disconnect this account? Synced content already in Contexo will be kept.")) return;
    setBusy(account.provider);
    try {
      const token = await getAccessJwt();
      await disconnectProvider(token, account.id);
      await refresh();
      setMessage("Account disconnected. Existing imported content is kept.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not disconnect this account.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="mx-auto w-full max-w-5xl">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">Connections</h1>
        <p className="mt-3 text-sm text-muted">Connect Google Drive or OneDrive, then choose which content to bring into Contexo.</p>
      </header>
      {message && <div role="status" className="mb-5 rounded-2xl border border-border bg-surface px-4 py-3 text-sm text-foreground">{message}</div>}
      <div className="grid gap-4 sm:grid-cols-2">
        {CONNECTION_PROVIDERS.map((provider) => {
          const account = accounts.find((item) => item.provider === API_PROVIDER[provider.id] && item.status !== "disconnected");
          const status = account?.status === "error" ? "Needs attention" : account ? "Connected" : "Not connected";
          return (
            <section key={provider.id} className="rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-base font-semibold text-foreground">{provider.name}</h2>
                <span className="rounded-full bg-accent-soft px-3 py-1 text-xs font-medium text-muted-strong">{loading ? "Loading…" : status}</span>
              </div>
              <p className="mt-3 min-h-10 text-sm text-muted">
                {account?.display_name ? `Connected as ${account.display_name}.` : "Import only the folders or files you select. Disconnecting keeps content already imported."}
              </p>
              {account && <p className="mt-2 text-xs text-muted">{account.last_successful_sync_at
                ? `Last successful import ${new Date(account.last_successful_sync_at).toLocaleString()}.`
                : "Initial import has not started yet."}</p>}
              <div className="mt-5 flex flex-wrap gap-2">
                {!account ? (
                  <button type="button" onClick={() => void connect(provider.id)} disabled={loading || busy === provider.id} className="rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-foreground disabled:opacity-50">
                    {busy === provider.id ? "Connecting…" : "Connect"}
                  </button>
                ) : (
                  <>
                    <button type="button" onClick={() => setManaging(managing === account.id ? null : account.id)} className="rounded-full border border-border px-4 py-2.5 text-sm font-semibold text-foreground">{managing === account.id ? "Close manager" : "Manage"}</button>
                    <button type="button" onClick={() => void connect(provider.id)} disabled={busy === provider.id} className="rounded-full border border-border px-4 py-2.5 text-sm font-semibold text-foreground disabled:opacity-50">Reconnect</button>
                    <button type="button" onClick={() => void disconnect(account)} disabled={busy === provider.id} className="rounded-full px-4 py-2.5 text-sm font-semibold text-muted hover:text-foreground disabled:opacity-50">Disconnect</button>
                  </>
                )}
              </div>
            </section>
          );
        })}
      </div>
      {managing && (() => {
        const account = accounts.find((item) => item.id === managing);
        return account ? <ResourceSelectionManager account={account} onClose={() => setManaging(null)} /> : null;
      })()}
    </div>
  );
}
