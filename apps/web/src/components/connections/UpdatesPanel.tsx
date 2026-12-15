"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";

import { applySyncSuggestions, checkSync, fetchSyncSuggestions, type SyncSuggestion } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { useImportFinished } from "@/lib/use-import-finished";

/**
 * New and updated files/pages for one imported folder or Notion page. Opening it also checks the
 * source again in the background. Nothing is imported until the user picks.
 */
export function UpdatesPanel({ folderId, itemId }: { folderId?: string; itemId?: string }) {
  const scopeKey = folderId ?? itemId ?? "";
  const params = useSearchParams();
  const panel = useRef<HTMLElement>(null);
  const [pending, setPending] = useState<SyncSuggestion[]>([]);
  // Rows being imported/ignored right now; each row only locks its own buttons.
  const [working, setWorking] = useState<Set<string>>(new Set());
  const [checking, setChecking] = useState(true);
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    const data = await fetchSyncSuggestions(await getAccessJwt(), folderId ? { folder_id: folderId } : { item_id: itemId as string });
    setPending(data.pending);
  }, [folderId, itemId]);

  useEffect(() => {
    let alive = true;
    void (async () => {
      try { await load(); } catch { /* shown after the check */ }
      try {
        await checkSync(await getAccessJwt(), folderId ? { folder_id: folderId } : { item_id: itemId as string });
        if (alive) { await load(); window.dispatchEvent(new Event("contexo-sync-changed")); }
      } catch {
        if (alive) setMessage("Couldn't check for updates right now. Showing what was found earlier.");
      } finally {
        if (alive) setChecking(false);
      }
    })();
    return () => { alive = false; };
  }, [scopeKey, load, folderId, itemId]);

  useImportFinished(() => { void load().catch(() => undefined); });

  // Arriving from the bell or Connections: bring the panel into view.
  useEffect(() => {
    if (params.get("updates") === "1" && pending.length) panel.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [params, pending.length]);

  /** Import or ignore one suggestion (or all of them) straight from its row. */
  async function act(kind: "import" | "ignore", ids: string[], key: string) {
    if (!ids.length) return;
    setWorking((current) => new Set(current).add(key)); setMessage("");
    try {
      const result = await applySyncSuggestions(await getAccessJwt(), kind === "import" ? { import_ids: ids, ignore_ids: [] } : { import_ids: [], ignore_ids: ids });
      setPending((current) => current.filter((item) => !ids.includes(item.id)));
      window.dispatchEvent(new Event("contexo-sync-changed"));
      if (kind === "import") {
        window.dispatchEvent(new Event("contexo-imports-changed"));
        setMessage(`Importing ${result.queued} ${result.queued === 1 ? "item" : "items"}. Progress shows in Imports.`);
      } else {
        setMessage(`Ignored. ${result.ignored === 1 ? "It" : "They"} won't be suggested again.`);
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not apply your choice.");
    } finally {
      setWorking((current) => { const next = new Set(current); next.delete(key); return next; });
    }
  }

  if (!pending.length && !message) {
    return checking ? <p className="mt-4 text-xs text-muted">Checking for new and updated items…</p> : null;
  }
  const source = pending[0]?.provider === "google_drive" ? "Drive" : "Notion";
  return (
    <section ref={panel} aria-labelledby={`updates-${scopeKey}`} className="cx-glow relative mt-6 overflow-hidden rounded-[22px] border border-border bg-surface p-5 shadow-[0_22px_40px_-30px_var(--card-shadow)]" style={{ "--c": "var(--accent)" } as React.CSSProperties}>
      <div className="relative flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id={`updates-${scopeKey}`} className="text-base font-semibold">{pending.length ? `${pending.length} ${pending.length === 1 ? "update" : "updates"} from ${source}` : "Updates"}</h2>
          <p className="text-xs text-muted">{checking ? "Checking again…" : "Added or changed since you imported."}</p>
        </div>
        {pending.length > 1 ? (
          <button type="button" disabled={working.size > 0} onClick={() => void act("import", pending.map((item) => item.id), "all")} className="rounded-full bg-accent px-3.5 py-1.5 text-xs font-semibold text-[#111111] disabled:opacity-50">
            {working.has("all") ? "Importing…" : "Import all"}
          </button>
        ) : null}
      </div>
      {pending.length ? (
        <ul className="relative mt-3 grid gap-1">
          {pending.map((item) => (
            <li key={item.id} className="flex items-center gap-3 rounded-xl px-2 py-2 hover:bg-accent-soft/60">
              <span className="min-w-0 flex-1 truncate text-sm">{item.title || "Untitled"}</span>
              <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${item.change === "new" ? "bg-ink text-on-ink" : "bg-accent-soft text-foreground"}`}>
                {item.change === "new" ? "New" : `Updated in ${source}`}
              </span>
              <button type="button" disabled={working.has("all") || working.has(item.id) || working.has(`ignore-${item.id}`)} onClick={() => void act("import", [item.id], item.id)} className="shrink-0 rounded-full bg-accent px-3 py-1 text-xs font-semibold text-[#111111] disabled:opacity-50">
                {working.has(item.id) ? "Importing…" : item.change === "new" ? "Import" : "Update"}
              </button>
              <button type="button" disabled={working.has("all") || working.has(item.id) || working.has(`ignore-${item.id}`)} onClick={() => void act("ignore", [item.id], `ignore-${item.id}`)} className="shrink-0 rounded-full border border-border px-3 py-1 text-xs font-semibold text-muted hover:text-foreground disabled:opacity-50">
                Ignore
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {message ? <p role="status" className="relative mt-3 text-xs text-muted">{message}</p> : null}
    </section>
  );
}
