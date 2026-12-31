"use client";

import cytoscape, { type Core } from "cytoscape";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { fetchBrain, fetchBrainNode, fetchUploadedFileUrl, searchBrain, type BrainDetails, type BrainGraph, type BrainNode } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

const tones: Record<string, string> = { link: "links", image: "images", text: "texts", pdf: "pdfs" };
const button = "rounded-xl border border-border bg-surface px-3 py-2 text-sm hover:bg-accent-soft disabled:opacity-50";
const message = (e: unknown) => e instanceof Error ? e.message : "Something went wrong.";

export function BrainWorkspace({ spaceId }: { spaceId: string }) {
  const host = useRef<HTMLDivElement>(null);
  const graph = useRef<Core | null>(null);
  const [data, setData] = useState<BrainGraph | null>(null);
  const [selection, setSelection] = useState<string | null>(null);
  const [details, setDetails] = useState<BrainDetails | null>(null);
  const [detailError, setDetailError] = useState("");
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<BrainNode[]>([]);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [focused, setFocused] = useState(false);
  const [searched, setSearched] = useState(false);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    let active = true;
    void getAccessJwt().then(token => fetchBrain(token, spaceId, 0, filter)).then(result => {
      if (active) { setData(result); setError(""); }
    }).catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [spaceId, filter, refresh]);

  useEffect(() => {
    if (!host.current) return;
    const element = host.current;
    const style = () => {
      const css = getComputedStyle(element);
      const color = (name: string) => css.getPropertyValue(name).trim();
      return [
        { selector: "node", style: { "background-color": color("--fmt-links"), width: 25, height: 25, label: "data(label)", color: color("--foreground"), "font-size": 10, "text-valign": "bottom", "text-margin-y": 7, "text-max-width": "105px", "text-wrap": "ellipsis", "min-zoomed-font-size": 8, "border-width": 1, "border-color": color("--border") } },
        ...Object.entries(tones).map(([type, tone]) => ({ selector: `node[content_type = '${type}']`, style: { "background-color": color(`--fmt-${tone}`) } })),
        { selector: "node[type = 'concept']", style: { "background-color": color("--accent"), width: 36, height: 36, "border-width": 2 } },
        { selector: "edge", style: { width: 1, "line-color": color("--muted"), opacity: 0.5 } },
        { selector: ".muted", style: { opacity: 0.15 } },
        { selector: ".active", style: { "border-color": color("--foreground"), "border-width": 3, "z-index": 10, "min-zoomed-font-size": 0 } },
        { selector: ".hidden", style: { display: "none" } },
      ] as cytoscape.StylesheetJson;
    };
    const cy = cytoscape({ container: element, style: style(), elements: [], minZoom: 0.2, maxZoom: 4 });
    graph.current = cy;
    cy.on("tap", "node", event => { setSelection(event.target.id()); setDetailError(""); setFocused(false); });
    cy.on("tap", event => { if (event.target === cy) { setSelection(null); setFocused(false); } });
    const observer = new ResizeObserver(() => cy.resize());
    observer.observe(element);
    const theme = new MutationObserver(() => cy.style(style()));
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => { theme.disconnect(); observer.disconnect(); cy.destroy(); graph.current = null; };
  }, []);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    if (!data) { cy.elements().remove(); return; }
    const elements = [...data.nodes.map(node => ({ group: "nodes" as const, data: node })), ...data.edges.map(edge => ({ group: "edges" as const, data: edge }))];
    const ids = new Set(elements.map(element => element.data.id));
    const hasNewNodes = data.nodes.some(node => !cy.getElementById(node.id).length);
    cy.batch(() => {
      cy.elements().filter(element => !ids.has(element.id())).remove();
      for (const element of elements) {
        const existing = cy.getElementById(element.data.id);
        if (existing.length) existing.data(element.data);
        else cy.add(element);
      }
    });
    if (cy.nodes().length && hasNewNodes) {
      cy.layout({ name: data.edges.length ? "cose" : "grid", padding: 60, animate: false }).run();
    }
  }, [data]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    cy.elements().removeClass("muted active hidden");
    if (!selection) return;
    const node = cy.getElementById(selection);
    if (!node.length) return;
    const neighborhood = node.closedNeighborhood();
    cy.elements().difference(neighborhood).addClass(focused ? "hidden" : "muted");
    node.addClass("active");
    if (focused) cy.fit(neighborhood, 70);
  }, [selection, focused, data]);

  useEffect(() => {
    if (!selection) return;
    let active = true;
    void getAccessJwt().then(token => fetchBrainNode(token, spaceId, selection)).then(result => {
      if (active) { setDetails(result); setDetailError(""); }
    }).catch(e => { if (active) setDetailError(message(e)); });
    return () => { active = false; };
  }, [selection, spaceId]);

  async function find(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setSearching(true); setSearched(false);
    try { const result = await searchBrain(await getAccessJwt(), spaceId, query.trim(), filter); setMatches(result.nodes); setSearched(true); }
    catch (e) { setError(message(e)); }
    finally { setSearching(false); }
  }

  function select(node: BrainNode) {
    setData(current => current && (current.nodes.some(item => item.id === node.id) ? current : { ...current, nodes: [...current.nodes, node] }));
    setSelection(node.id); setDetailError(""); setFocused(false);
    requestAnimationFrame(() => { const cy = graph.current; const target = cy?.getElementById(node.id); if (cy && target?.length) cy.animate({ center: { eles: target }, zoom: Math.max(cy.zoom(), 1) }, { duration: 250 }); });
  }

  async function more() {
    if (!data || data.metadata.next_offset === null) return;
    setBusy(true);
    try {
      const result = await fetchBrain(await getAccessJwt(), spaceId, data.metadata.next_offset, filter);
      setData(current => current && ({ ...result, nodes: [...new Map([...current.nodes, ...result.nodes].map(node => [node.id, node])).values()] }));
    } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }

  function reset() {
    setSelection(null); setFocused(false); setQuery(""); setMatches([]); setSearched(false); setFilter("");
    graph.current?.elements().removeClass("muted active hidden"); graph.current?.fit(undefined, 60);
    setRefresh(value => value + 1);
  }

  async function openFile(item: BrainDetails) {
    try { const result = await fetchUploadedFileUrl(await getAccessJwt(), item.item_id); if (/^https?:\/\//i.test(result.url)) window.open(result.url, "_blank", "noopener,noreferrer"); }
    catch (e) { setDetailError(message(e)); }
  }

  const displayedDetails = details?.id === selection ? details : null;
  return <section className="w-full">
    <Link href="/brain" className="text-sm text-muted hover:text-foreground">← Brain Collections</Link>
    <header className="mt-4 flex flex-wrap items-end justify-between gap-3"><div><h1 className="text-3xl font-semibold">{data?.space.name || "Brain"}</h1><p className="mt-1 text-sm text-muted">{data ? `${data.metadata.item_count} ${data.metadata.item_count === 1 ? "item" : "items"}${data.metadata.concept_count ? ` · ${data.metadata.concept_count} ${data.metadata.concept_count === 1 ? "concept" : "concepts"}` : ""}` : "Collection knowledge graph"}</p></div><Link href={`/spaces/${spaceId}`} className={button}>Open Collection</Link></header>
    <div className="mt-5 flex flex-wrap gap-2"><form className="flex min-w-52 flex-1 gap-2" onSubmit={find}><input aria-label="Search Brain" className="min-w-0 flex-1 rounded-xl border border-border bg-surface px-4 text-sm" placeholder="Find an item…" disabled={searching} value={query} onChange={e => { setQuery(e.target.value); setMatches([]); setSearched(false); }} /><button className={button} disabled={searching}>Search</button></form>
      <select aria-label="Content type" className={button} disabled={busy || searching} value={filter} onChange={e => { setFilter(e.target.value); setSelection(null); setMatches([]); setSearched(false); setError(""); setData(null); }}><option value="">All content</option>{Object.keys(tones).map(type => <option key={type} value={type}>{type}</option>)}</select><button onClick={reset} disabled={busy || searching} className={button}>Reset</button></div>
    {searched && <div className="mt-2 rounded-xl border border-border bg-surface p-2 text-sm" aria-live="polite">{matches.length ? matches.map(node => <button className="block w-full rounded-lg px-3 py-2 text-left hover:bg-accent-soft" key={node.id} onClick={() => select(node)}>{node.label} <span className="text-muted">· {node.content_type}</span></button>) : <p className="p-2 text-muted">No matching items.</p>}</div>}
    {error && <p role="alert" className="mt-3 text-sm text-danger">{error} <button className="underline" onClick={() => setRefresh(value => value + 1)}>Retry</button></p>}
    <div className="mt-4 grid min-h-[560px] gap-3 lg:grid-cols-[minmax(0,1fr)_280px]">
      <div className="relative overflow-hidden rounded-2xl border border-border bg-surface" style={{ backgroundImage: "radial-gradient(var(--border) 1px, transparent 1px)", backgroundSize: "22px 22px" }}><div ref={host} aria-label="Interactive knowledge graph" className="h-[560px] w-full" />
        {!data && !error && <div className="absolute inset-0 grid place-items-center text-sm text-muted pointer-events-none">Loading graph…</div>}
        {data?.nodes.length === 0 && <div className="absolute inset-0 grid place-items-center text-sm text-muted pointer-events-none">No items in this Collection view.</div>}
        <div className="absolute bottom-4 left-4 flex gap-2"><button aria-label="Zoom in" className={button} onClick={() => { const cy = graph.current; if (cy) cy.zoom(cy.zoom() * 1.25); }}>+</button><button aria-label="Zoom out" className={button} onClick={() => { const cy = graph.current; if (cy) cy.zoom(cy.zoom() / 1.25); }}>−</button><button className={button} onClick={() => graph.current?.fit(undefined, 60)}>Fit</button></div>
        {data?.metadata.next_offset != null && <button className={`${button} absolute bottom-4 right-4`} disabled={busy} onClick={more}>{busy ? "Loading…" : "Load more items"}</button>}
      </div>
      <aside className="rounded-2xl border border-border bg-surface p-5"><h2 className="text-sm font-semibold">{selection ? "Node details" : "Explore your Collection"}</h2>
        {!selection ? <><p className="mt-3 text-sm text-muted">Select an item to see its details. Search to locate saved content.</p><div className="mt-5 space-y-2 text-xs text-muted">{Object.entries(tones).map(([type,tone]) => <div key={type} className="flex items-center gap-2"><span className="h-3 w-3 rounded-full" style={{ background: `var(--fmt-${tone})` }} />{type}</div>)}</div></> : displayedDetails ? <><h3 className="mt-4 text-lg font-semibold break-words">{displayedDetails.label}</h3><p className="mt-2 text-sm text-muted">{displayedDetails.content_type} · {displayedDetails.processing_status.replaceAll("_", " ")}</p><p className="mt-2 text-sm text-muted break-words">{displayedDetails.source_domain || displayedDetails.source_section}</p>{displayedDetails.description && <p className="mt-4 text-sm break-words">{displayedDetails.description}</p>}
        {displayedDetails.source_url && /^https?:\/\//i.test(displayedDetails.source_url) ? <a className="mt-4 block text-sm underline" href={displayedDetails.source_url} target="_blank" rel="noopener noreferrer">Open original ↗</a> : displayedDetails.has_file && <button className={`${button} mt-4`} onClick={() => void openFile(displayedDetails)}>Open file ↗</button>}
        <p className="mt-6 text-xs font-semibold text-muted">Connections</p><p className="mt-2 text-sm text-muted">{displayedDetails.related_concepts.length > 0 && `${displayedDetails.related_concepts.length} concepts · `}{displayedDetails.connected_items.length} related items</p><button className={`${button} mt-3`} onClick={() => setFocused(value => !value)}>{focused ? "Show all nodes" : "Explore neighborhood"}</button></> : !detailError && <p className="mt-3 text-sm text-muted">Loading details…</p>}
        {detailError && selection && <p role="alert" className="mt-3 text-sm text-danger">{detailError}</p>}
        <div className="mt-6 max-h-48 overflow-auto border-t border-border pt-3"><h3 className="mb-2 text-xs font-semibold text-muted">Visible items</h3>{data?.nodes.map(node => <button key={node.id} aria-pressed={selection === node.id} className="block w-full truncate rounded-lg px-2 py-1.5 text-left text-sm hover:bg-accent-soft aria-pressed:bg-accent-soft" onClick={() => select(node)}>{node.label}</button>)}</div>
      </aside>
    </div>
  </section>;
}
