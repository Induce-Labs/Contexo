"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { SavedItemActions } from "@/components/items/SavedItemActions";
import { PdfCard } from "@/components/items/pdfs/PdfCard";
import { fetchUploadFormatItems, fetchUploadedFileUrl, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { FORMAT_NAMES } from "./FormatFolders";
import { GridListSwitch } from "@/components/ui/ViewSwitch";
import { UploadFiles } from "./UploadFiles";

export function FormatItems({ group }: { group: string }) {
  const [view,setView]=useState<"grid"|"list">("grid"); const [items,setItems]=useState<ItemResponse[]>([]); const [loading,setLoading]=useState(true); const [loadingMore,setLoadingMore]=useState(false); const [hasMore,setHasMore]=useState(false); const [error,setError]=useState(""); const [notice,setNotice]=useState("");
  const refresh=useCallback(async()=>{try { const result=await fetchUploadFormatItems(await getAccessJwt(),group); setItems(result.items); setHasMore(result.items.length===50); } catch(e) { setError(e instanceof Error?e.message:"Could not load files."); } finally { setLoading(false); }},[group]);
  useEffect(()=>{void Promise.resolve().then(refresh);},[refresh]);
  async function loadMore(){if(loadingMore||!hasMore)return;setLoadingMore(true);try{const result=await fetchUploadFormatItems(await getAccessJwt(),group,50,items.length);setItems(current=>[...current,...result.items]);setHasMore(result.items.length===50);}catch(e){setError(e instanceof Error?e.message:"Could not load more files.");}finally{setLoadingMore(false);}}
  async function open(item: ItemResponse) { if(item.source_url){window.open(item.source_url,"_blank","noopener,noreferrer");return;} try { const {url}=await fetchUploadedFileUrl(await getAccessJwt(),item.id); window.open(url,"_blank","noopener,noreferrer"); } catch(e){setError(e instanceof Error?e.message:"Could not open file.");} }
  return <section className="w-full"><Link href="/categories/pdfs" className="text-sm text-muted hover:underline">← Other formats</Link><div className="mt-5 rounded-xl border border-border bg-surface p-6"><div className="flex flex-wrap items-start justify-between gap-4"><div><h1 className="text-2xl font-semibold">{FORMAT_NAMES[group] || "Files"}</h1><p className="mt-1 text-sm text-muted">{items.length}{hasMore?"+":""} {items.length===1&&!hasMore?"file":"files"}</p></div><div className="ml-auto flex flex-wrap items-center justify-end gap-3"><GridListSwitch label="File view" view={view} onChange={setView}/><UploadFiles group={group} onComplete={()=>void refresh()}/></div></div>{error&&<p role="alert" className="mt-4 text-sm text-red-600">{error}</p>}{notice&&<p role="status" className="mt-4 text-sm text-muted">{notice}</p>}{loading?<p className="mt-6 text-sm text-muted">Loading…</p>:items.length===0?<p className="mt-8 rounded-2xl border border-dashed border-border p-8 text-center text-sm text-muted">No files here yet. Upload a file to get started.</p>:<div className={view==="grid"?"mt-6 cx-grid":"mt-6 flex flex-col gap-4"}>{items.map(item=><div className="relative" key={item.id}><PdfCard item={item} onOpen={()=>void open(item)}/><SavedItemActions item={item} name={item.title || "Untitled"} onStatus={setNotice} onError={setError} onDeleted={()=>setItems(current=>current.filter(x=>x.id!==item.id))} onRenamed={updated=>setItems(current=>current.map(x=>x.id===item.id?{...x,...updated}:x))}/></div>)}</div>}{!loading&&hasMore&&<div className="mt-6 flex justify-center"><button type="button" onClick={()=>void loadMore()} disabled={loadingMore} className="rounded-full border border-border px-5 py-2 text-sm font-medium disabled:opacity-60">{loadingMore?"Loading…":"Load more files"}</button></div>}</div></section>;
}
