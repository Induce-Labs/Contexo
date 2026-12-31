"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { createSpace } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

export function CreateSpaceForm() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) { setError("Enter a name for this Collection."); return; }
    setBusy(true); setError("");
    try { const token = await getAccessJwt(); const space = await createSpace(token, { name: name.trim(), description: description.trim() || undefined }); setOpen(false); setName(""); setDescription(""); router.push(`/spaces/${space.id}`); router.refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not create Collection."); }
    finally { setBusy(false); }
  }
  return <><button onClick={() => setOpen(true)} className="h-10 rounded-[10px] bg-ink px-5 text-sm font-semibold text-on-ink">Create collection</button>{open ? <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}><form onSubmit={submit} className="w-full max-w-md overflow-hidden rounded-3xl bg-surface shadow-xl"><div className="px-6 pb-4 pt-5"><h2 className="text-sm font-medium text-muted">Create a collection</h2><label className="mt-5 block text-xs font-medium text-muted">Name<input autoFocus maxLength={120} value={name} onChange={e => setName(e.target.value)} className="mt-1 w-full rounded-none border-0 border-b-2 border-border bg-transparent pb-2 text-2xl font-semibold text-foreground outline-none transition-colors focus:border-ink focus-visible:outline-none" /></label><label className="mt-5 block text-xs font-medium text-muted">Description <span className="font-normal">(optional)</span><textarea maxLength={1000} value={description} onChange={e => setDescription(e.target.value)} rows={3} className="mt-1 w-full resize-none rounded-none border-0 border-b-2 border-transparent bg-transparent py-1 text-[15px] font-normal text-foreground outline-none transition-colors focus:border-ink focus-visible:outline-none" /></label>{error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}</div><div className="flex justify-end gap-2 bg-accent-soft px-4 py-3"><button type="button" onClick={() => setOpen(false)} className="rounded-full px-4 py-2 text-sm">Cancel</button><button disabled={busy} className="rounded-full bg-foreground px-4 py-2 text-sm font-semibold text-background">{busy ? "Creating…" : "Create collection"}</button></div></form></div> : null}</>;
}
