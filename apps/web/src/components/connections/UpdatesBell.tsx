"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { apiGet, checkSync, fetchSyncUpdates, syncTargetHref, type SyncUpdateGroup } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

/** "2 new · 1 updated" */
export function describeCounts(group: Pick<SyncUpdateGroup, "new_count" | "updated_count" | "provider">): string {
  const parts = [];
  if (group.new_count) parts.push(`${group.new_count} new ${group.provider === "notion" ? (group.new_count === 1 ? "page" : "pages") : (group.new_count === 1 ? "file" : "files")}`);
  if (group.updated_count) parts.push(`${group.updated_count} updated`);
  return parts.join(" · ");
}

// Also refreshed on load and window focus. Longer than Neon's idle timeout, so an open tab lets the database sleep.
const BELL_REFRESH_MS = 15 * 60_000;

/** Shared loader: the bell and the Connections cards both show pending updates. */
export function useSyncUpdates() {
  const [groups, setGroups] = useState<SyncUpdateGroup[]>([]);
  const [total, setTotal] = useState(0);
  const refresh = useCallback(async () => {
    try {
      const data = await fetchSyncUpdates(await getAccessJwt());
      setGroups(data.items);
      setTotal(data.total);
    } catch {
      // Updates are a hint; a failed refresh keeps the last known list.
    }
  }, []);
  useEffect(() => {
    void Promise.resolve().then(refresh);
    const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, BELL_REFRESH_MS);
    const onFocus = () => void refresh();
    window.addEventListener("focus", onFocus);
    window.addEventListener("contexo-sync-changed", onFocus);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", onFocus); window.removeEventListener("contexo-sync-changed", onFocus); };
  }, [refresh]);
  return { groups, total, refresh };
}

const CONNECTIONS = [{ key: "google-drive", name: "Google Drive", color: "var(--fmt-drive)" }, { key: "notion", name: "Notion", color: "var(--fmt-notion)" }];

/** Connections whose authorization lapsed and must be reconnected. */
function useConnectionAlerts() {
  const [alerts, setAlerts] = useState<typeof CONNECTIONS>([]);
  useEffect(() => {
    const refresh = async () => {
      try {
        const accessToken = await getAccessJwt();
        const results = await Promise.allSettled(CONNECTIONS.map((c) => apiGet<{ needs_reauthorization: boolean }>(`/connections/${c.key}/status`, { accessToken })));
        setAlerts(CONNECTIONS.filter((_, i) => { const r = results[i]; return r.status === "fulfilled" && r.value.needs_reauthorization; }));
      } catch {
        // Alerts are a hint; keep the last known list.
      }
    };
    void refresh();
    const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, BELL_REFRESH_MS);
    window.addEventListener("focus", refresh);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", refresh); };
  }, []);
  return alerts;
}

/** Bell in the top bar: a count of new/updated files and pages, grouped by folder. */
export function UpdatesBell() {
  const { groups, total: updates, refresh } = useSyncUpdates();
  const alerts = useConnectionAlerts();
  const total = updates + alerts.length;
  const [open, setOpen] = useState(false);
  const [checking, setChecking] = useState(false);
  async function checkNow() {
    setChecking(true);
    try { await checkSync(await getAccessJwt()); await refresh(); } catch { /* keep the last known list */ } finally { setChecking(false); }
  }
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    window.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", close); window.removeEventListener("keydown", escape); };
  }, [open]);
  return (
    <div ref={root} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={total ? `Updates: ${total} waiting` : "Updates"}
        className="relative flex h-11 w-11 items-center justify-center rounded-full border border-border bg-glass text-foreground backdrop-blur-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink"
      >
        <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
        </svg>
        {total > 0 ? (
          <span className="absolute -right-1 -top-1 grid h-5 min-w-5 place-items-center rounded-full bg-ink px-1 text-[10px] font-bold text-on-ink">{total > 99 ? "99+" : total}</span>
        ) : null}
      </button>
      {open ? (
        <div role="dialog" aria-label="Updates" className="absolute right-0 top-13 z-50 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-border bg-surface p-2 shadow-[0_18px_40px_-18px_var(--card-shadow)]">
          <p className="px-3 pb-1 pt-2 text-xs font-bold uppercase tracking-[0.08em] text-muted">Updates from your connections</p>
          {alerts.length ? (
            <ul>
              {alerts.map((alert) => (
                <li key={alert.key}>
                  <Link href="/connections" onClick={() => setOpen(false)} className="flex items-start gap-3 rounded-xl px-3 py-2.5 hover:bg-accent-soft">
                    <span className="mt-1 h-2.5 w-2.5 shrink-0 rounded-full bg-[var(--danger)]" aria-hidden />
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-semibold text-foreground">{alert.name} needs attention</span>
                      <span className="block text-xs text-muted">Reconnect it to keep syncing.</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
          {groups.length ? (
            <ul className="max-h-80 overflow-auto">
              {groups.map((group) => (
                <li key={`${group.target}-${group.id}`}>
                  <Link href={syncTargetHref(group)} onClick={() => setOpen(false)} className="flex items-start gap-3 rounded-xl px-3 py-2.5 hover:bg-accent-soft">
                    <span className="mt-1 h-2.5 w-2.5 shrink-0 rounded-[4px]" style={{ background: group.provider === "notion" ? "var(--fmt-notion)" : "var(--fmt-drive)" }} aria-hidden />
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-semibold text-foreground">{group.name}</span>
                      <span className="block text-xs text-muted">{group.provider === "notion" ? "Notion" : "Google Drive"} · {describeCounts(group)}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : alerts.length ? null : (
            <p className="px-3 py-4 text-sm text-muted">You&rsquo;re up to date. New files and pages in your imported folders will show up here.</p>
          )}
          <button type="button" disabled={checking} onClick={() => void checkNow()} className="mt-1 block w-full rounded-xl px-3 py-2 text-left text-xs font-semibold text-muted hover:bg-accent-soft hover:text-foreground disabled:opacity-50">{checking ? "Checking…" : "Check now"}</button>
        </div>
      ) : null}
    </div>
  );
}
