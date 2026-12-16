"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { IMPORT_FINISHED_EVENT } from "@/lib/use-import-finished";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Job = { id: string; provider: string; status: string; cancel_requested: boolean; updated_at: string; progress: { label?: string; phase?: string; pages_fetched?: number; done?: number; total?: number; imported?: number; skipped?: number; failed?: { id: string; reason: string }[]; warnings?: string[] } };

export function ImportJobs() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [dismissed, setDismissed] = useState<string[]>([]);
  const [now, setNow] = useState(0);
  const runningIds = useRef<Set<string> | null>(null);
  const refresh = useCallback(async () => {
    try {
      const result = await apiGet<{items: Job[]}>("/import-jobs", { accessToken: await getAccessJwt() });
      // A job that was running last time and isn't now has finished: tell lists to show the new items.
      const running = new Set(result.items.filter(job => job.status === "queued" || job.status === "running").map(job => job.id));
      if (runningIds.current && [...runningIds.current].some(id => !running.has(id))) window.dispatchEvent(new Event(IMPORT_FINISHED_EVENT));
      runningIds.current = running;
      setJobs(result.items); setNow(Date.now()); setError("");
    } catch { setError("Import status is temporarily unavailable."); }
  }, []);
  useEffect(() => {
    void Promise.resolve().then(refresh);
    const update = () => { setOpen(true); void refresh(); };
    window.addEventListener("contexo-imports-changed", update);
    return () => window.removeEventListener("contexo-imports-changed", update);
  }, [refresh]);
  const hasActiveJobs = jobs.some(job => job.status === "queued" || job.status === "running");
  useEffect(() => {
    if (!hasActiveJobs) return;
    const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, 4000);
    const onVisibility = () => { if (!document.hidden) void refresh(); };
    document.addEventListener("visibilitychange", onVisibility);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisibility); };
  }, [hasActiveJobs, refresh]);
  async function cancel(id: string) {
    try { await apiPost(`/import-jobs/${encodeURIComponent(id)}/cancel`, {}, { accessToken: await getAccessJwt() }); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not cancel import."); }
  }
  const visibleJobs = jobs.filter(job => !dismissed.includes(job.id) && (
    job.status === "queued" || job.status === "running" ||
    now - Date.parse(job.updated_at) < (job.status === "completed_with_errors" ? 90000 : 15000)
  ));
  if (!visibleJobs.length && !error) return null;
  const active = visibleJobs.filter(job => job.status === "queued" || job.status === "running").length;
  return <aside className="fixed bottom-4 right-4 z-50 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-border bg-surface p-4 shadow-xl" aria-label="Imports">
    <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full justify-between text-left text-sm font-semibold"><span>Imports {active > 0 ? `(${active} active)` : ""}</span><span>{open ? "−" : "+"}</span></button>
    {open && <div className="mt-3 max-h-80 space-y-3 overflow-auto">{error && <p role="status" className="text-xs text-muted">{error}</p>}{visibleJobs.map(job => <div key={job.id} className="rounded-xl border border-border p-3 text-sm"><div className="flex justify-between gap-2"><strong>{job.provider === "notion" ? "Notion" : "Google Drive"}</strong><span className="text-muted">{job.cancel_requested && job.status === "running" ? "Cancelling…" : job.status.replaceAll("_", " ")}</span></div>{job.progress.label && <p className="mt-1 truncate text-xs text-muted">{job.progress.label}</p>}<progress aria-label={`${job.provider} import progress`} className="mt-2 h-2 w-full" {...(job.status === "running" && job.progress.phase === "fetching_notion" ? {} : { value: job.progress.done || 0, max: Math.max(job.progress.total || 0, 1) })} />{job.status === "running" && job.progress.phase === "fetching_notion" && <p className="mt-1 text-xs text-muted">Fetching Notion pages · {job.progress.pages_fetched || 0} found</p>}<p className="mt-1 text-xs text-muted">{job.progress.done || 0} of {job.progress.total || 0} processed · {job.progress.imported || 0} saved · {job.progress.skipped || 0} already saved · {job.progress.failed?.length || 0} failed</p>{job.progress.failed?.map((failure, index) => <p key={index} className="mt-1 text-xs text-red-600">{failure.reason}</p>)}{job.progress.warnings?.map((warning, index) => <p key={index} className="mt-1 text-xs text-muted">{warning}</p>)}{(job.status === "queued" || job.status === "running") && !job.cancel_requested ? <button type="button" onClick={() => void cancel(job.id)} className="mt-2 text-xs underline">Cancel import</button> : (job.status !== "queued" && job.status !== "running") && <button type="button" onClick={() => setDismissed(current => [...current, job.id])} className="mt-2 text-xs underline">Dismiss</button>}</div>)}</div>}
  </aside>;
}
