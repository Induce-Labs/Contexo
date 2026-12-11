"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { FolderGlyph } from "@/components/categories/FolderGlyph";
import { fetchUploadFormats } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { UploadFiles } from "./UploadFiles";

export const FORMAT_NAMES: Record<string,string> = { pdfs:"PDFs", documents:"Documents", "text-files":"Text files", spreadsheets:"Spreadsheets", presentations:"Presentations", other:"Other" };

export function FormatFolders() {
  const [counts,setCounts]=useState<Record<string,number>>({}); const [error,setError]=useState("");
  const refresh=useCallback(async()=>{try { const result=await fetchUploadFormats(await getAccessJwt()); setCounts(Object.fromEntries(result.items.map(item=>[item.id,item.count]))); } catch(e) { setError(e instanceof Error?e.message:"Could not load format folders."); }},[]);
  useEffect(()=>{void Promise.resolve().then(refresh);},[refresh]);
  return <section className="mb-5 rounded-[24px] border border-border bg-surface p-6"><div className="flex flex-wrap items-start justify-between gap-4"><div><h2 className="text-lg font-semibold">File formats</h2><p className="mt-1 text-sm text-muted">Your uploaded files, grouped by format.</p></div><UploadFiles onComplete={()=>void refresh()}/></div>{error&&<p role="alert" className="mt-4 text-sm text-red-600">{error}</p>}<div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{Object.entries(FORMAT_NAMES).map(([id,name])=><Link key={id} href={`/categories/pdfs/formats/${id}`} className="rounded-[20px] border border-border px-5 py-4 hover:bg-accent-soft/40"><FolderGlyph tone="pdfs"/><p className="text-sm font-semibold">{name}</p><p className="mt-1 text-xs text-muted">{counts[id] === undefined ? "Loading…" : `${counts[id]} ${counts[id]===1?"item":"items"}`}</p></Link>)}</div></section>;
}
