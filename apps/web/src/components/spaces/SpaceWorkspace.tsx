"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { ItemCardRouter, type ItemCardEnrichment } from "@/components/items/ItemCardRouter";
import { SavedItemActions } from "@/components/items/SavedItemActions";
import { displayedItemTitle } from "@/components/items/links/link-preview";
import { FolderCard, providerTone } from "@/components/categories/FolderCard";
import { Masonry } from "@/components/ui/Masonry";
import { ItemRow } from "@/components/items/ItemRow";
import { GridListSwitch } from "@/components/ui/ViewSwitch";
import { fetchSpaceFolders, removeFolderFromSpace, type SpaceFolder, fetchSpace, fetchSpaceItems, fetchSpaceExtractionContent, streamSpaceExtractions, refreshSpaceExtraction, retrySpaceIndexing, updateSpace, deleteSpace, removeItemFromSpace, fetchUploadedFileUrl, type ItemResponse, type SpaceResponse, type SpaceExtraction, type SpaceExtractionContent } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { extractionErrorMessage } from "@/lib/extraction-error";

const emptyEnrichment: ItemCardEnrichment = { reelCaptions:{},reelCovers:{},profilePhotos:{},linkedInPhotos:{},xAvatars:{},brokenCovers:{},markCoverBroken:()=>{},markProfileThumbBad:()=>{} };

type StepState = "done" | "partial" | "running" | "failed" | "waiting";

/** One segment of an item's Saved → Extracted → Indexed bar. */
function Step({ state, label, pct, progressLabel }: { state: StepState; label: string; pct?: number; progressLabel?: string }) {
  const width = state === "waiting" ? 0 : state === "running" ? Math.max(8, pct ?? 55) : state === "partial" ? 70 : 100;
  const color = state === "failed" ? "bg-[#e0603a]" : state === "running" ? "animate-pulse bg-[#9a6bff]" : "bg-ink";
  return (
    <div className="min-w-0">
      <div role={progressLabel ? "progressbar" : undefined} aria-label={progressLabel} aria-valuenow={progressLabel ? pct : undefined} className="h-1.5 overflow-hidden rounded-full bg-border">
        <div className={`h-full rounded-full transition-all ${color}`} style={{ width: `${width}%` }} />
      </div>
      <p className={`mt-1.5 truncate text-[11px] ${state === "failed" ? "text-red-600" : state === "waiting" ? "text-muted" : "text-foreground"}`}>{label}</p>
    </div>
  );
}

function ExtractionProgressCard({x,title,onRetry,spaceId}:{x:SpaceExtraction;title:string;onRetry:(indexing:boolean)=>Promise<void>;spaceId:string}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [content, setContent] = useState("Loading…");
  const [source, setSource] = useState<SpaceExtractionContent|null>(null);
  const [retrying, setRetrying] = useState(false);
  async function retry(indexing:boolean) {
    setRetrying(true);
    try { await onRetry(indexing); } finally { setRetrying(false); }
  }
  async function openContent() {
    setContent("Loading…");
    setSource(null);
    dialog.current?.showModal();
    try {
      const result = await fetchSpaceExtractionContent(await getAccessJwt(), spaceId, x.item_id);
      setContent(result.text || "No extracted text is available.");
      setSource(result);
    } catch {
      setContent("Could not load the extracted content.");
    }
  }
  const isPost=x.extraction_type==="social_post";
  const isProfile=x.extraction_type==="social_profile";
  const isDocument=x.extraction_type==="document";
  const isImage=x.extraction_type==="image";
  const extractionMessage=x.message;
  const reelTotal=x.reels_total||0, reelDone=x.reels_completed||0;
  const stagePct=isDocument?({downloading_file:8,detecting_format:15,extracting_text:Math.min(78,20+Math.round(55*x.pages_completed/Math.max(1,x.pages_total))),running_ocr:Math.min(88,65+Math.round(20*x.pages_completed/Math.max(1,x.pages_total))),structuring_content:94}[x.stage]||20):x.stage==="processing_reels"?Math.min(95,75+Math.round(20*reelDone/Math.max(1,reelTotal))):x.stage==="extracting_posts"?55:x.status==="running"?20:0;
  const pct=x.status==="completed"||x.status==="partially_completed"?100:stagePct;
  const labels:Record<string,string>={fetching_profile:"Fetching profile",extracting_posts:"Extracting posts",processing_reels:"Processing transcripts",downloading_file:"Downloading file",detecting_format:"Detecting format",extracting_text:"Extracting text",running_ocr:"Running OCR",structuring_content:"Structuring content"};
  const label=x.status==="completed"?"Completed":x.status==="partially_completed"?"Partially extracted":x.status==="failed"?"Failed":x.status==="running"?(labels[x.stage]||"In progress"):x.status==="retrying"?"Retrying":x.status==="nothing_to_extract"?"Nothing to extract":x.status==="not_started"?"Not started":"Queued";
  const countLabel=isPost?"Individual post / Reel":isProfile?`${x.posts_total?`${x.posts_completed}/${x.posts_total} posts`:x.status==="completed"||x.status==="partially_completed"?`${x.posts_completed} posts`:`${x.posts_completed} posts fetched`}${reelTotal?` · transcripts ${reelDone}/${reelTotal}`:""}`:isImage?extractionMessage||"Image OCR":isDocument?x.pages_total?`${x.pages_completed}/${x.pages_total} pages processed`:"Document text extraction":x.extraction_type==="text"?"Saved text":x.extraction_type?"Webpage content extraction":"No extraction";
  const indexingLabel=x.status==="nothing_to_extract"?"Not searchable":!x.indexing_status?"Index":x.indexing_status==="completed"?"Indexed":x.indexing_status==="running"?(x.indexing_stage==="embedding"?"Generating embeddings":"Chunking content"):x.indexing_status==="pending"?"Indexing queued":x.indexing_status==="retrying"?"Retrying indexing":x.indexing_status==="skipped"?"No text to index":x.indexing_status==="dead"?"Indexing failed":"Indexing cancelled";
  const extractionState:StepState=x.status==="completed"?"done":x.status==="partially_completed"?"partial":x.status==="failed"?"failed":x.status==="running"||x.status==="retrying"?"running":"waiting";
  const indexingState:StepState=x.indexing_status==="completed"?"done":x.indexing_status==="running"||x.indexing_status==="retrying"?"running":x.indexing_status==="dead"?"failed":"waiting";
  const canView=x.has_extracted_content ?? (x.status==="completed"||x.status==="partially_completed");
  const action="rounded-full border border-border px-3 py-1.5 text-xs hover:bg-accent-soft disabled:opacity-50";
  return (
    <div className="rounded-2xl border border-border bg-surface px-4 py-3.5">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <p className="min-w-0 flex-1 truncate text-sm font-medium">{title} <span className="ml-1 text-xs font-normal text-muted">· {countLabel}</span></p>
        <div className="flex flex-wrap gap-2">
          {canView&&<button type="button" className={action} onClick={() => void openContent()}>View extracted text</button>}
          {(x.status==="failed"||x.status==="partially_completed")&&<button type="button" disabled={retrying} className={action} onClick={()=>void retry(false)}>{retrying?"Retrying…":"Retry extraction"}</button>}
          {x.indexing_status==="dead"&&<button type="button" disabled={retrying} className={action} onClick={()=>void retry(true)}>{retrying?"Retrying…":"Retry indexing"}</button>}
        </div>
      </div>
      <div className="mt-3 grid grid-cols-3 gap-1.5">
        <Step state="done" label="Saved" />
        <Step state={extractionState} label={x.status==="completed"?"Extracted":label} pct={pct} progressLabel={`${title} extraction`} />
        <Step state={indexingState} label={indexingLabel} />
      </div>
      {x.last_error&&<p className="mt-2 text-xs text-red-600">{extractionErrorMessage(x.last_error)}</p>}
      {x.indexing_status==="dead"&&<p className="mt-2 text-xs text-red-600">Indexing failed. Retry indexing to continue from the saved extraction.</p>}
      <dialog ref={dialog} aria-label={`Extracted text for ${title}`} className="m-auto max-h-[80vh] w-[min(90vw,44rem)] overflow-auto rounded-xl border border-border bg-surface p-5 text-foreground backdrop:bg-black/60">
        <div className="flex items-start justify-between gap-4">
          <h2 className="font-semibold">{title}</h2>
          <form method="dialog"><button type="submit" className="text-sm underline">Close</button></form>
        </div>
        {source?.source_url&&/^https?:\/\//i.test(source.source_url)&&<a className="mt-2 inline-block text-xs underline" href={source.source_url} target="_blank" rel="noopener noreferrer">Open original source</a>}
        {source?.provenance_warning&&<p className="mt-2 text-xs text-muted">{source.provenance_warning}</p>}
        <div aria-live="polite" className="mt-4 whitespace-pre-wrap break-words text-sm">{content}</div>
      </dialog>
    </div>
  );
}

export function SpaceWorkspace({ spaceId }: { spaceId: string }) {
  const router = useRouter();
  const itemRequestId = useRef(0);
  const [optionsOpen,setOptionsOpen]=useState(false); const [type,setType]=useState(""); const [source,setSource]=useState(""); const [page,setPage]=useState(0); const [space,setSpace]=useState<SpaceResponse|null>(null); const [items,setItems]=useState<ItemResponse[]>([]); const [q,setQ]=useState(""); const [sort,setSort]=useState("added"); const [view,setView]=useState<"grid"|"list">("grid"); const [busy,setBusy]=useState(true); const [error,setError]=useState(""); const [notice,setNotice]=useState("");
  const [confirmDelete,setConfirmDelete]=useState(false); const [deleting,setDeleting]=useState(false);
  const cancelDelete=useCallback(()=>setConfirmDelete(false),[]);
  const [folders,setFolders]=useState<SpaceFolder[]>([]); const [extractions,setExtractions]=useState<SpaceExtraction[]>([]); const [activeTab,setActiveTab]=useState<"items"|"extraction">("items");
  const loadOverview=useCallback(async()=>{try{const token=await getAccessJwt();const [s,f]=await Promise.all([fetchSpace(token,spaceId),fetchSpaceFolders(token,spaceId)]);setSpace(s);setFolders(f.items);}catch(e){setError(e instanceof Error?e.message:"Could not load this Collection.");}},[spaceId]);
  const reloadItems=useCallback(async()=>{const request=++itemRequestId.current;setBusy(true);setError("");try{const i=await fetchSpaceItems(await getAccessJwt(),spaceId,{q:q||undefined,sort,content_type:type||undefined,source_section:source||undefined,offset:String(page*100)});if(request===itemRequestId.current)setItems(i.items);}catch(e){if(request===itemRequestId.current)setError(e instanceof Error?e.message:"Could not load Collection items.");}finally{if(request===itemRequestId.current)setBusy(false);}},[spaceId,q,sort,type,source,page]);
  useEffect(()=>{void Promise.resolve().then(loadOverview);},[loadOverview]);
  useEffect(()=>{
    const delay=q?300:0;
    const timer=setTimeout(()=>void reloadItems(),delay);
    return()=>clearTimeout(timer);
  },[reloadItems,q]);
  const [streamStatus,setStreamStatus]=useState<"connecting"|"live"|"reconnecting"|"unavailable">("connecting");
  useEffect(()=>{
    let controller:AbortController|null=null;
    let stopped=false;
    const connect=()=>{
      if(stopped||document.hidden||controller)return;
      controller=new AbortController();
      const current=controller;
      let retryDelay=1500;
      void (async()=>{
        while(!stopped&&!current.signal.aborted){
          try{await streamSpaceExtractions(await getAccessJwt(),spaceId,current.signal,rows=>{
            if(current.signal.aborted||stopped)return;
            setExtractions(rows);setStreamStatus("live");retryDelay=1500;
          });}
          catch(error){
            if(current.signal.aborted||stopped)return;
            if(error instanceof Error&&"status" in error&&[401,403,404].includes(Number((error as {status:number}).status))){setStreamStatus("unavailable");return;}
          }
          if(!current.signal.aborted&&!stopped){
            setStreamStatus("reconnecting");
            await new Promise<void>(resolve=>{
              const finish=()=>{clearTimeout(timer);current.signal.removeEventListener("abort",finish);resolve();};
              const timer=setTimeout(finish,retryDelay);
              current.signal.addEventListener("abort",finish,{once:true});
            });
            retryDelay=Math.min(retryDelay*2,30000);
          }
        }
      })().finally(()=>{if(controller===current)controller=null;});
    };
    const onVisibility=()=>{if(document.hidden){controller?.abort();controller=null;}else connect();};
    connect();
    document.addEventListener("visibilitychange",onVisibility);
    return()=>{stopped=true;controller?.abort();document.removeEventListener("visibilitychange",onVisibility);};
  },[spaceId]);
  async function retryExtraction(itemId:string,indexing:boolean){
    setError("");
    try{
      const token=await getAccessJwt();
      if(indexing)await retrySpaceIndexing(token,spaceId,itemId);
      else await refreshSpaceExtraction(token,spaceId,itemId);
      setNotice(indexing?"Indexing retry requested.":"Extraction retry requested.");
    }catch(e){setError(e instanceof Error?e.message:"Could not retry ingestion.");}
  }
  async function edit(){if(!space)return;const name=window.prompt("Collection name",space.name);if(name===null)return;const description=window.prompt("Description (leave blank for none)",space.description||"");if(description===null)return;try{const token=await getAccessJwt();setSpace(await updateSpace(token,spaceId,{name,description:description||null}));}catch(e){setError(e instanceof Error?e.message:"Could not update Collection.");}}
  async function removeSpace(){setDeleting(true);try{await deleteSpace(await getAccessJwt(),spaceId);router.push("/spaces");}catch(e){setConfirmDelete(false);setDeleting(false);setError(e instanceof Error?e.message:"Could not delete Collection.");}}
  async function openItem(item:ItemResponse){if(item.source_url){window.open(item.source_url,"_blank","noopener,noreferrer");return;}try{const result=await fetchUploadedFileUrl(await getAccessJwt(),item.id);window.open(result.url,"_blank","noopener,noreferrer");}catch(e){setError(e instanceof Error?e.message:"Could not open file.");}}
  async function removeFolder(folder:SpaceFolder){try{await removeFolderFromSpace(await getAccessJwt(),spaceId,folder.id);setFolders(cur=>cur.filter(x=>x.id!==folder.id));}catch(e){setError(e instanceof Error?e.message:"Could not remove folder.");}}
  async function removeItem(item:ItemResponse){try{await removeItemFromSpace(await getAccessJwt(),spaceId,item.id);setItems(cur=>cur.filter(x=>x.id!==item.id));setSpace(cur=>cur?{...cur,item_count:Math.max(0,cur.item_count-1)}:cur);}catch(e){setError(e instanceof Error?e.message:"Could not remove item.");}}
  return <section className="w-full"><Link href="/spaces" className="text-sm text-muted hover:text-foreground">← Collections</Link>{space&&<header className="mt-5 flex flex-wrap items-start justify-between gap-4"><div><h1 className="text-3xl font-semibold">{space.name}</h1><p className="mt-2 text-sm text-muted">{space.description||"No description"}</p><p className="mt-2 text-xs text-muted">{folders.length>0&&`${folders.length} ${folders.length===1?"folder":"folders"} · `}{space.item_count} items</p></div><div className="flex items-center gap-2"><Link href={`/brain/${spaceId}`} className="rounded-full border border-border px-4 py-2 text-sm">Open Brain</Link><div className="relative"><button aria-haspopup="menu" aria-expanded={optionsOpen} onClick={()=>setOptionsOpen(!optionsOpen)} className="rounded-full border border-border px-4 py-2 text-sm">Collection options</button>{optionsOpen&&<div role="menu" className="absolute right-0 z-30 mt-2 w-44 rounded-xl border border-border bg-surface p-1 shadow-lg"><button role="menuitem" onClick={()=>{setOptionsOpen(false);void edit()}} className="block w-full px-3 py-2 text-left text-sm">Edit Collection</button><button role="menuitem" onClick={()=>{setOptionsOpen(false);setConfirmDelete(true)}} className="block w-full px-3 py-2 text-left text-sm">Delete Collection</button></div>}</div></div></header>}<div role="tablist" aria-label="Collection sections" className="mt-6 flex gap-2 border-b border-border"><button role="tab" aria-selected={activeTab==="items"} onClick={()=>setActiveTab("items")} className={`border-b-2 px-4 py-2 text-sm ${activeTab==="items"?"border-foreground font-medium":"border-transparent text-muted"}`}>Items</button><button role="tab" aria-selected={activeTab==="extraction"} onClick={()=>setActiveTab("extraction")} className={`border-b-2 px-4 py-2 text-sm ${activeTab==="extraction"?"border-foreground font-medium":"border-transparent text-muted"}`}>Extraction{extractions.some(x=>x.status==="running"||x.status==="pending")&&<span className="ml-2">•</span>}</button></div>
    <div className={`${activeTab==="items"?"":"hidden"} mt-6 flex flex-wrap gap-2`}><input aria-label="Search this Collection" placeholder="Search this Collection" value={q} onChange={e=>{setPage(0);setQ(e.target.value)}} className="h-10 min-w-52 flex-1 rounded-full border border-border bg-background px-4 text-sm"/><select aria-label="Sort items" value={sort} onChange={e=>{setPage(0);setSort(e.target.value)}} className="rounded-full border border-border bg-background px-3 text-sm"><option value="added">Recently added</option><option value="updated">Recently updated</option><option value="name_asc">Name A–Z</option><option value="name_desc">Name Z–A</option></select><select aria-label="Content type" value={type} onChange={e=>{setPage(0);setType(e.target.value)}} className="rounded-full border border-border bg-background px-3 text-sm"><option value="">All types</option><option value="link">Links</option><option value="image">Images</option><option value="text">Text</option><option value="pdf">PDFs</option></select><select aria-label="Source" value={source} onChange={e=>{setPage(0);setSource(e.target.value)}} className="rounded-full border border-border bg-background px-3 text-sm"><option value="">All sources</option><option value="linkedin">LinkedIn</option><option value="youtube">YouTube</option><option value="instagram">Instagram</option><option value="x">X</option><option value="websites">Websites</option><option value="others">Others</option></select><GridListSwitch view={view} onChange={setView}/></div>
    {error&&<p role="alert" className="mt-5 text-sm text-red-600">{error}</p>}{notice&&<p role="status" className="mt-4 text-sm text-muted">{notice}</p>}<div className={activeTab==="extraction"?"mt-5 space-y-2":"hidden"} aria-live="polite">{streamStatus!=="live"&&<p className="text-xs text-muted">{streamStatus==="connecting"?"Loading extraction status…":streamStatus==="reconnecting"?"Reconnecting to live updates…":"Live updates unavailable. Reopen this Collection to try again."}</p>}{streamStatus==="live"&&!extractions.length&&<p className="text-sm text-muted">No extraction jobs for this Collection yet.</p>}{extractions.length>0&&<div className="space-y-2">{extractions.map(x=><ExtractionProgressCard key={x.item_id} spaceId={spaceId} x={x} title={x.title||items.find(i=>i.id===x.item_id)?.title||"Saved item"} onRetry={(indexing)=>retryExtraction(x.item_id,indexing)}/>)}</div>}</div><div className={activeTab==="items"?"":"hidden"}>{!busy&&folders.length>0&&!(q||type||source)&&<div className="mt-6 cx-grid">{folders.map(folder=><div key={folder.id} className="relative min-w-0"><Link href={`/spaces/${spaceId}/folders/${folder.id}`} className="block rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"><FolderCard tone={providerTone(folder.provider)} name={folder.name} source={folder.provider==="notion"?"NOTION":"DRIVE"} meta={`${folder.item_count} ${folder.item_count===1?"item":"items"}`}/></Link><button type="button" onClick={()=>void removeFolder(folder)} aria-label={`Remove ${folder.name} from this Collection`} className="absolute right-2 top-2 rounded-full border border-border bg-surface px-2.5 py-1 text-xs text-muted hover:text-foreground">Remove</button></div>)}</div>}{busy?<p className="mt-6 text-sm text-muted">Loading…</p>:!items.length&&folders.length&&!(q||type||source)?null:!items.length?<div className="mt-8 rounded-2xl border border-dashed border-border p-10 text-center"><p className="font-medium">{q||type||source ? "No matching items" : "This Collection is empty"}</p><p className="mt-2 text-sm text-muted">Add saved items or folders from Added Items to get started.</p><Link href="/recents" className="mt-4 inline-block text-sm underline">Go to Added Items</Link></div>:(()=>{const renderItem=(item:ItemResponse)=><article key={item.id} onContextMenu={event=>{event.preventDefault();event.currentTarget.querySelector<HTMLButtonElement>('[aria-label="Item actions"]')?.click()}} className="relative min-w-0">{view==="list"?<ItemRow item={item} onOpen={it=>void openItem(it)}/>:<ItemCardRouter item={item} onOpen={it=>void openItem(it)} enrichment={emptyEnrichment}/>}<SavedItemActions item={item} name={displayedItemTitle(item,{})} onStatus={setNotice} onError={setError} onDeleted={()=>{setItems(cur=>cur.filter(x=>x.id!==item.id));setSpace(cur=>cur?{...cur,item_count:Math.max(0,cur.item_count-1)}:cur)}} onRenamed={updated=>setItems(cur=>cur.map(x=>x.id===item.id?updated:x))} onRemoveFromSpace={()=>void removeItem(item)} inRow={view==="list"} /><span className="sr-only">{displayedItemTitle(item,{})}</span></article>;return view==="grid"?<div className="mt-6"><Masonry items={items}>{renderItem}</Masonry></div>:<div className="mt-6 flex flex-col gap-2.5">{items.map(renderItem)}</div>;})()}{(page>0||items.length===100)&&<div className="mt-6 flex gap-3"><button disabled={page===0} onClick={()=>setPage(page-1)} className="rounded-full border border-border px-4 py-2 disabled:opacity-50">Previous</button><span className="py-2 text-sm">Page {page+1}</span><button disabled={items.length<100} onClick={()=>setPage(page+1)} className="rounded-full border border-border px-4 py-2 disabled:opacity-50">Next</button></div>}</div><ConfirmDialog open={confirmDelete} title="Delete this Collection?" description={`“${space?.name}” will be deleted. Its items will remain in Added Items.`} busy={deleting} onCancel={cancelDelete} onConfirm={()=>void removeSpace()} /></section>;
}
