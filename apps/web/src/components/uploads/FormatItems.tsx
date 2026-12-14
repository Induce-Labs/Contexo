"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { SavedItemActions } from "@/components/items/SavedItemActions";
import { PdfCard } from "@/components/items/pdfs/PdfCard";
import { fetchUploadFormatItems, fetchUploadedFileUrl, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { FORMAT_NAMES } from "./FormatFolders";
import { UploadFiles } from "./UploadFiles";

export function FormatItems({ group }: { group: string }) {
  const [view,setView]=useState<"grid"|"list">("grid"); const [items,setItems]=useState<ItemResponse[]>([]); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  const refresh=useCallback(async()=>{try { setItems((await fetchUploadFormatItems(await getAccessJwt(),group)).items); } catch(e) { setError(e instanceof Error?e.message:"Could not load files."); } finally { setLoading(false); }},[group]);
  useEffect(()=>{void Promise.resolve().then(refresh);},[refresh]);
  async function open(item: ItemResponse) { if(item.source_url){window.open(item.source_url,"_blank","noopener,noreferrer");return;} try { const {url}=await fetchUploadedFileUrl(await getAccessJwt(),item.id); window.open(url,"_blank","noopener,noreferrer"); } catch(e){setError(e instanceof Error?e.message:"Could not open file.");} }
  return <section className="w-full"><Link href="/categories/pdfs" className="text-sm text-muted hover:underline">← Other formats</Link><div className="mt-5 flex flex-wrap items-start justify-between gap-4"><div><h1 className="text-2xl font-semibold">{FORMAT_NAMES[group] || "Files"}</h1><p className="mt-1 text-sm text-muted">{items.length} {items.length===1?"file":"files"}</p></div><div className="ml-auto flex flex-col items-end gap-3"><div role="group" aria-label="File view" className="inline-flex rounded-full bg-accent-soft p-1"><button type="button" aria-pressed={view==="grid"} onClick={()=>setView("grid")} className={`rounded-full px-4 py-2 text-xs font-semibold capitalize transition-colors ${view==="grid"?"bg-accent text-[#111111]":"text-muted-strong hover:text-foreground"}`}>Grid</button><button type="button" aria-pressed={view==="list"} onClick={()=>setView("list")} className={`rounded-full px-4 py-2 text-xs font-semibold capitalize transition-colors ${view==="list"?"bg-accent text-[#111111]":"text-muted-strong hover:text-foreground"}`}>List</button></div><UploadFiles group={group} onComplete={()=>void refresh()}/></div></div>{error&&<p role="alert" className="mt-4 text-sm text-red-600">{error}</p>}{loading?<p className="mt-6 text-sm text-muted">Loading…</p>:items.length===0?<p className="mt-8 rounded-2xl border border-dashed border-border p-8 text-center text-sm text-muted">No files here yet. Upload a file to get started.</p>:<div className={view==="grid"?"mt-6 cx-grid":"mt-6 flex flex-col gap-4"}>{items.map(item=><div className="relative" key={item.id}><PdfCard item={item} onOpen={()=>void open(item)}/><SavedItemActions item={item} name={item.title || "Untitled"} onStatus={setError} onDeleted={()=>setItems(current=>current.filter(x=>x.id!==item.id))} onRenamed={updated=>setItems(current=>current.map(x=>x.id===item.id?{...x,...updated}:x))}/>{item.byte_size!=null&&<p className="mt-1 text-xs text-muted">{item.title?.includes(".") ? item.title.split(".").pop()?.toUpperCase() + " · " : ""}{(item.byte_size/1024).toFixed(1)} KB</p>}</div>)}</div>}</section>;
}
