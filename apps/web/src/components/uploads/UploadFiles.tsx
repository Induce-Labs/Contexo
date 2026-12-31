"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { PlusIcon } from "@/components/icons";
import { uploadFile } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

const DOCUMENTS = ".pdf,.doc,.docx,.odt,.txt,.md,.rtf,.xls,.xlsx,.csv,.ods,.ppt,.pptx,.odp,.epub,.html,.htm";
const IMAGES = ".jpg,.jpeg,.png,.webp,.gif";
const FORMAT_GROUPS = [
  ["Documents", "PDF, DOC, DOCX, ODT, TXT, MD, RTF"],
  ["Spreadsheets", "XLS, XLSX, CSV, ODS"],
  ["Presentations", "PPT, PPTX, ODP"],
  ["Images", "JPG, JPEG, PNG, WebP, GIF"],
  ["Other", "EPUB, HTML, HTM"],
];
const isImage = (file: File) => IMAGES.split(",").some((ext) => file.name.toLowerCase().endsWith(ext));

export function UploadFiles({ group, images = false, onComplete, trigger, mixed = false, buttonClass }: {
  group?: string; images?: boolean; onComplete?: () => void;
  /** One "Upload or import" button that takes files and images together and closes once all are in. */
  mixed?: boolean; buttonClass?: string;
  /** Replaces the usual button with a plus carrying this class. */
  trigger?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState("");
  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) { if (event.key === "Escape" && !busy) setOpen(false); }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, busy]);
  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true); setStatus("");
    const failures: string[] = []; let success = 0;
    try {
      const token = await getAccessJwt();
      for (const file of Array.from(files)) {
        try { await uploadFile(token, file, images || (mixed && isImage(file)) ? "images" : group); success++; }
        catch (error) { failures.push(`${file.name}: ${error instanceof Error ? error.message : "Upload failed."}`); }
      }
      setStatus([success ? `Uploaded ${success} ${success === 1 ? "file" : "files"}.` : "", ...failures].filter(Boolean).join(" "));
      if (success) onComplete?.();
      if (mixed && !failures.length) setOpen(false);
    } catch (error) { setStatus(error instanceof Error ? error.message : "Could not upload files."); }
    finally { setBusy(false); if (input.current) input.current.value = ""; }
  }
  return <div className={trigger ? "contents" : "ml-auto shrink-0"}><button type="button" aria-label={trigger ? (images ? "Upload images" : "Upload files") : undefined} onClick={() => { setStatus(""); setOpen(true); }} className={trigger ?? buttonClass ?? "rounded-full bg-ink px-4 py-2 text-sm font-semibold text-on-ink"}>{trigger ? <PlusIcon className="h-[38%] w-[38%]" /> : mixed ? <><PlusIcon className="h-4 w-4" />Upload or import</> : images ? "Upload images" : "Upload files"}</button>{open && <div role="dialog" aria-modal="true" aria-labelledby="upload-files-title" className="fixed inset-0 z-50 flex items-center justify-center p-4"><button type="button" aria-label="Close upload dialog" disabled={busy} onClick={() => setOpen(false)} className="absolute inset-0 bg-black/40"/><div className="relative max-h-full w-full max-w-md overflow-y-auto rounded-xl border border-border bg-surface p-6 shadow-xl"><div className="flex items-start justify-between gap-4"><div><h2 id="upload-files-title" className="text-xl font-semibold text-foreground">{mixed ? "Upload or import" : images ? "Add images" : "Add files"}</h2><p className="mt-2 text-sm text-muted">Select {images ? "images" : mixed ? "files or images" : "files"} from your device to add to your Added Items.</p></div><button type="button" aria-label="Close" disabled={busy} onClick={() => setOpen(false)} className="rounded-full border border-border px-3 py-1 text-foreground disabled:opacity-50">×</button></div><div onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); if (!busy) void upload(event.dataTransfer.files); }} className="mt-5 rounded-2xl border border-dashed border-border bg-background p-4"><p className="text-sm font-medium text-foreground">Drop files here or choose files below</p><p className="mt-3 text-sm font-medium text-foreground">Supported formats</p>{mixed ? <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs leading-relaxed text-muted">{FORMAT_GROUPS.map(([name, list]) => <div key={name} className="contents"><dt className="font-medium text-foreground">{name}</dt><dd>{list}</dd></div>)}</dl> : <p className="mt-2 text-xs leading-relaxed text-muted">{images ? "JPG, JPEG, PNG, WebP, GIF" : "PDF, DOC, DOCX, ODT, TXT, MD, RTF, XLS, XLSX, CSV, ODS, PPT, PPTX, ODP, EPUB, HTML, HTM"}</p>}<p className="mt-3 text-xs text-muted">Maximum size: 25 MB per file. You can choose several at once.</p>{(images || mixed) && <p className="mt-1 text-xs text-muted">Text in images and scanned pages is read in English only.</p>}</div><input ref={input} type="file" multiple accept={images ? IMAGES : mixed ? `${DOCUMENTS},${IMAGES}` : DOCUMENTS} className="sr-only" onChange={event => void upload(event.target.files)} />{status && <p role="status" className="mt-4 text-sm text-muted">{status}</p>}{mixed && <p className="mt-4 text-sm text-muted">Folders from Google Drive or Notion? <Link href="/connections" className="font-medium text-foreground underline">Import from Connections</Link></p>}<div className="mt-6 flex justify-end gap-2"><button type="button" disabled={busy} onClick={() => setOpen(false)} className="rounded-full border border-border px-4 py-2 text-sm font-medium disabled:opacity-50">Close</button><button type="button" disabled={busy} onClick={() => input.current?.click()} className="rounded-full bg-ink px-4 py-2 text-sm font-semibold text-on-ink disabled:opacity-50">{busy ? "Uploading…" : "Choose files"}</button></div></div></div>}</div>;
}
