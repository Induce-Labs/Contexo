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
    if (!name.trim()) { setError("Enter a name for this Space."); return; }
    setBusy(true); setError("");
    try { const token = await getAccessJwt(); const space = await createSpace(token, { name: name.trim(), description: description.trim() || undefined }); setOpen(false); setName(""); setDescription(""); router.push(`/spaces/${space.id}`); router.refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not create Space."); }
    finally { setBusy(false); }
  }
  return <><button onClick={() => setOpen(true)} className="h-10 rounded-full bg-foreground px-5 text-sm font-semibold text-background">Create Space</button>{open ? <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}><form onSubmit={submit} className="w-full max-w-md rounded-3xl bg-surface p-6 shadow-xl"><h2 className="text-xl font-semibold">Create a Space</h2><label className="mt-5 block text-sm font-medium">Name<input autoFocus maxLength={120} value={name} onChange={e => setName(e.target.value)} className="mt-2 h-11 w-full rounded-xl border border-border bg-background px-3" /></label><label className="mt-4 block text-sm font-medium">Description <span className="font-normal text-muted">(optional)</span><textarea maxLength={1000} value={description} onChange={e => setDescription(e.target.value)} rows={3} className="mt-2 w-full rounded-xl border border-border bg-background p-3" /></label>{error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}<div className="mt-5 flex justify-end gap-2"><button type="button" onClick={() => setOpen(false)} className="rounded-full px-4 py-2 text-sm">Cancel</button><button disabled={busy} className="rounded-full bg-foreground px-4 py-2 text-sm font-semibold text-background">{busy ? "Creating…" : "Create Space"}</button></div></form></div> : null}</>;
}
