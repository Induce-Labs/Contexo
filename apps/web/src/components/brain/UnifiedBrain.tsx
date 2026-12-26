"use client";

import cytoscape, { type Core } from "cytoscape";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchUnfiledBrain, fetchUnifiedBrain, fetchUnifiedEvidence, fetchUnifiedNeighbors, fetchUnifiedNode,
  fetchUploadedFileUrl, searchUnifiedBrain,
  type UnifiedDetails, type UnifiedEvidence, type UnifiedGraph, type UnifiedNode,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { brainAiOffered } from "@/lib/features";
import { layoutBrain } from "./layout";
import { emptyMessage, kindOptions, summary, withTimeout, type KindCounts } from "./view-state";

const button = "rounded-xl border border-border bg-surface px-3 py-2 text-sm hover:bg-accent-soft disabled:opacity-50 aria-pressed:bg-accent-soft";
const contentTypes = ["link", "image", "text", "pdf"];
// One colour per Space, carried by its hub, its lines and the items only it holds. All read on both themes.
const spaceColors = ["#6d5ef0", "#0f9d8f", "#d6457f", "#3d9a47", "#b8860b", "#2f7fe0", "#e0631c", "#9b59b6"];
const message = (e: unknown) => e instanceof Error ? e.message : "Something went wrong.";
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const web = (url?: string | null) => url && /^https?:\/\//i.test(url) ? url : null;

// Pages are merged by id, so loading more never drops earlier nodes or edges.
function merge(current: UnifiedGraph, next: UnifiedGraph, cursor: string | null = current.cursor): UnifiedGraph {
  const byId = <T extends { id: string }>(a: T[], b: T[]) => [...new Map([...a, ...b].map(x => [x.id, x])).values()];
  return { ...next, nodes: byId(current.nodes, next.nodes), edges: byId(current.edges, next.edges), cursor };
}

type Focus = { space: string; mode: "highlight" | "isolate" } | null;
// How far each Space has been loaded. Other responses carry no paging, so it is kept apart from the graph.
type Pages = Record<string, { cursor: string | null; total: number; expanded: boolean }>;

const pagesOf = (graph: UnifiedGraph): Pages => Object.fromEntries(graph.nodes.filter(n => n.type === "space")
  .map(n => [n.space_id!, { cursor: n.cursor ?? null, total: n.match_count ?? n.item_count ?? 0, expanded: false }]));

export function UnifiedBrain({ initialSpace }: { initialSpace?: string }) {
  const host = useRef<HTMLDivElement>(null);
  const graph = useRef<Core | null>(null);
  const fitted = useRef("");
  const generation = useRef(0);
  const asked = useRef(new Set<string>());
  const pendingFit = useRef<Focus>(null);
  const [pages, setPages] = useState<Pages>({});
  const [data, setData] = useState<UnifiedGraph | null>(null);
  const [unfiled, setUnfiled] = useState<UnifiedGraph | null>(null);
  const [filter, setFilter] = useState({ content_type: "", kind: "" });
  const [focus, setFocus] = useState<Focus>(initialSpace ? { space: initialSpace, mode: "highlight" } : null);
  const [selection, setSelection] = useState<string | null>(null);
  // The answer, or failure, of the details request for one node.
  const [details, setDetails] = useState<{ node: string; value?: UnifiedDetails; error?: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  // Totals do not depend on the filters, so the last ones stay while a filtered view loads.
  const [totals, setTotals] = useState<KindCounts | null>(null);
  const [evidence, setEvidence] = useState<{ key: string; value: UnifiedEvidence } | null>(null);
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<UnifiedNode[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);

  const run = useCallback(async (work: (token: string) => Promise<void>) => {
    setBusy(true); setError("");
    try { await work(await getAccessJwt()); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }, []);

  useEffect(() => {
    let active = true;
    void getAccessJwt().then(token => fetchUnifiedBrain(token, filter)).then(result => {
      if (!active) return;
      generation.current += 1; asked.current.clear();
      setData(result); setPages(pagesOf(result)); setTotals(result.counts); setError("");
    }).catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [filter, refresh]);

  const shown = useMemo(() => data && unfiled ? merge(data, unfiled) : data, [data, unfiled]);
  const spaces = useMemo(() => shown?.nodes.filter(n => n.type === "space") ?? [], [shown]);

  useEffect(() => {
    if (!host.current) return;
    const element = host.current;
    const style = () => {
      const css = getComputedStyle(element);
      const color = (name: string) => css.getPropertyValue(name).trim();
      return [
        { selector: "node", style: { width: 22, height: 22, label: "data(label)", color: color("--foreground"), "font-size": 11, "text-valign": "bottom", "text-margin-y": 6, "text-max-width": "110px", "text-wrap": "ellipsis", "min-zoomed-font-size": 8, "background-color": color("--muted"), "border-width": 1, "border-color": color("--border") } },
        { selector: "node[tint]", style: { "background-color": "data(tint)" } },
        { selector: "node[?shared]", style: { "background-color": color("--surface"), "border-width": 3, "border-color": color("--foreground") } },
        { selector: "node[type = 'concept']", style: { "background-color": color("--accent"), shape: "hexagon", width: 30, height: 30 } },
        { selector: "node[type = 'entity']", style: { "background-color": color("--accent"), shape: "diamond", width: 30, height: 30 } },
        { selector: "node[type = 'topic']", style: { "background-color": color("--muted"), shape: "round-rectangle", width: 20, height: 20 } },
        { selector: "node[?unfiled]", style: { opacity: 0.6 } },
        { selector: "node[type = 'hub']", style: { width: "data(size)", height: "data(size)", "background-color": "data(tint)", "border-width": 6, "border-color": "data(tint)", "border-opacity": 0.25, "font-size": "data(font)", "font-weight": "bold", "text-margin-y": 10, "text-max-width": "220px", "min-zoomed-font-size": 0, "text-background-color": color("--surface"), "text-background-opacity": 0.85, "text-background-padding": "4px", "text-background-shape": "roundrectangle" } },
        { selector: "node[type = 'region']", style: { width: "data(size)", height: "data(size)", shape: "ellipse", "background-color": color("--accent"), "background-opacity": 0.06, "border-width": 1, "border-style": "dashed", "font-size": "data(font)", "text-valign": "top", "text-margin-y": -6, "text-max-width": "data(size)", "min-zoomed-font-size": 0, "z-index-compare": "manual", "z-index": 0, events: "no" } },
        { selector: "edge", style: { width: 1, "line-color": color("--muted"), opacity: 0.45, "curve-style": "haystack" } },
        { selector: "edge[tint]", style: { width: 1.5, "line-color": "data(tint)", opacity: 0.55 } },
        { selector: ".muted", style: { opacity: 0.12 } },
        { selector: ".active", style: { "border-color": color("--foreground"), "border-width": 3, "min-zoomed-font-size": 0 } },
        { selector: ".hidden", style: { display: "none" } },
      ] as cytoscape.StylesheetJson;
    };
    const cy = cytoscape({ container: element, style: style(), elements: [], minZoom: 0.03, maxZoom: 4, autoungrabify: true, textureOnViewport: true, hideEdgesOnViewport: true, pixelRatio: 1 });
    graph.current = cy;
    cy.on("tap", "node", event => {
      // A hub chooses its Space; anything else opens its details.
      if (event.target.data("type") !== "hub") return setSelection(event.target.id());
      setSelection(null); setFocus({ space: event.target.id().slice("space:".length), mode: "highlight" });
    });
    cy.on("tap", event => { if (event.target === cy) setSelection(null); });
    const observer = new ResizeObserver(() => cy.resize());
    observer.observe(element);
    const theme = new MutationObserver(() => cy.style(style()));
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => { theme.disconnect(); observer.disconnect(); cy.destroy(); graph.current = null; };
  }, []);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    if (!shown) { cy.elements().remove(); return; }
    const links = shown.edges.filter(e => e.type === "mentions");
    const { positions, regions, unfiled: patch } = layoutBrain(shown.nodes, links);
    // Every item is tied to each Space that holds it. A Space's id is also its hub's id on the canvas.
    const hubs = shown.nodes.filter(n => n.type === "space");
    const tints = new Map(hubs.map((n, i) => [n.id, spaceColors[i % spaceColors.length]]));
    const wanted: cytoscape.ElementDefinition[] = [
      ...regions.map(r => {
        const hub = hubs.find(n => n.space_id === r.id)!;
        const size = Math.min(96, 44 + 5 * Math.sqrt(hub.item_count ?? 0));
        return { group: "nodes" as const, selectable: false, position: { x: r.x, y: r.y }, data: { id: hub.id, type: "hub", label: hub.label, tint: tints.get(hub.id), size, font: Math.max(15, r.radius / 14) } };
      }),
      ...(patch ? [{ group: "nodes" as const, selectable: false, position: { x: patch.x, y: patch.y }, data: { id: "unfiled", type: "region", label: "Unfiled", size: patch.radius * 2, font: Math.max(24, patch.radius / 5) } }] : []),
      ...shown.nodes.filter(n => n.type !== "space").map(n => {
        const shared = (n.space_ids?.length ?? 0) > 1;
        const tint = n.type === "item" && !shared && n.space_ids?.length ? tints.get(`space:${n.space_ids[0]}`) : undefined;
        return { group: "nodes" as const, data: { ...n, shared: n.type === "item" && shared, ...(tint && { tint }) }, position: { ...positions.get(n.id)! } };
      }),
      ...shown.edges.map(e => ({ group: "edges" as const, data: { ...e, ...(tints.has(e.target) && { tint: tints.get(e.target) }) } })),
    ];
    // Only what differs is touched, so loading more does not redraw from nothing.
    cy.batch(() => {
      const ids = new Set(wanted.map(element => element.data.id));
      cy.elements().filter(element => !ids.has(element.id())).remove();
      for (const element of wanted) {
        const existing = cy.getElementById(element.data.id!);
        if (!existing.length) cy.add(element);
        else { existing.data(element.data); if (existing.isNode()) existing.position(element.position!); }
      }
    });
    const key = `${regions.length}:${Boolean(patch)}`;
    if (fitted.current !== key && cy.nodes().length) { cy.fit(undefined, 40); fitted.current = key; }
    const fit = pendingFit.current;
    if (!fit) return;
    pendingFit.current = null;
    // A frame later, so a Space that grew is measured at its new size; anything still moving is stopped.
    requestAnimationFrame(() => {
      const hub = cy.destroyed() ? null : cy.getElementById(`space:${fit.space}`);
      if (hub?.length) cy.stop(true).animate({ fit: { eles: fit.mode === "isolate" ? cy.elements(":visible") : hub.closedNeighborhood(), padding: 40 } }, { duration: 300 });
    });
  }, [shown]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements().removeClass("muted active hidden");
      if (focus) {
        const outside = cy.nodes().filter(n => {
          if (n.data("type") === "region" || n.data("type") === "hub") return n.id() !== `space:${focus.space}`;
          return !(n.data("space_ids") as string[] | undefined)?.includes(focus.space);
        });
        outside.addClass(focus.mode === "isolate" ? "hidden" : "muted");
        outside.connectedEdges().addClass(focus.mode === "isolate" ? "hidden" : "muted");
      }
      const node = selection ? cy.getElementById(selection) : null;
      if (node?.length) {
        const around = node.closedNeighborhood();
        cy.elements("[type != 'region'][type != 'hub']").difference(around).addClass("muted");
        around.removeClass("muted");
        node.addClass("active");
      }
    });
  }, [shown, focus, selection]);

  useEffect(() => {
    if (!selection) return;
    let active = true;
    void withTimeout(getAccessJwt().then(token => fetchUnifiedNode(token, selection)), 20_000).then(result => {
      if (!active) return;
      setDetails({ node: selection, value: result });
      // Subjects arrive with the item's details; add them to the canvas without another request.
      // A kind filter still applies to what is added.
      const subjects = result.connected.filter(n => !filter.kind || n.type === filter.kind);
      if (result.type === "item" && subjects.length) setData(current => {
        if (!current?.nodes.some(n => n.id === result.id)) return current;
        const edges = subjects.map(n => ({ id: `mentions:${result.id}:${n.id}`, source: result.id, target: n.id, type: "mentions" as const }));
        return merge(current, { ...current, nodes: subjects, edges });
      });
    }).catch(e => { if (active) setDetails({ node: selection, error: message(e) }); });
    return () => { active = false; };
  }, [selection, filter.kind, attempt]);

  const loadSpace = useCallback((space: string, cursor: string | null, mode: "highlight" | "isolate") => {
    const started = generation.current;
    void run(async token => {
      const found = await fetchUnifiedBrain(token, { ...filter, space_id: space, cursor, limit: cursor ? "100" : undefined });
      if (started !== generation.current) return;
      pendingFit.current = { space, mode };
      setData(current => current && merge(current, found));
      setPages(current => ({ ...current, [space]: { total: current[space]?.total ?? 0, cursor: found.cursor, expanded: true } }));
    }).finally(() => { asked.current.delete(space); });
  }, [filter, run]);

  // A chosen Space, from a pill or the address, gets its subjects and its own paging.
  useEffect(() => {
    if (!focus || pages[focus.space]?.expanded !== false || asked.current.has(focus.space)) return;
    asked.current.add(focus.space);
    loadSpace(focus.space, null, focus.mode);
  }, [focus, pages, loadSpace]);

  function jump(node: UnifiedNode) {
    setSelection(node.id);
    requestAnimationFrame(() => { const cy = graph.current; const target = cy?.getElementById(node.id); if (cy && target?.length) cy.animate({ center: { eles: target }, zoom: Math.max(cy.zoom(), 1) }, { duration: 250 }); });
  }

  const select = (node: UnifiedNode) => {
    if (shown?.nodes.some(n => n.id === node.id)) return jump(node);
    void run(async token => {
      const found = await fetchUnifiedNeighbors(token, node.id);
      setData(current => current && merge(current, found));
      jump(node);
    });
  };

  const highlight = (space: string, mode: "highlight" | "isolate") => {
    const off = focus?.space === space && focus.mode === mode;
    setFocus(off ? null : { space, mode });
    if (off) return;
    // A selection elsewhere would dim the Space just chosen.
    setSelection(null);
    requestAnimationFrame(() => {
      const cy = graph.current;
      const hub = cy?.getElementById(`space:${space}`);
      if (cy && hub?.length) cy.animate({ fit: { eles: mode === "isolate" ? cy.elements(":visible") : hub.closedNeighborhood(), padding: 40 } }, { duration: 300 });
    });
  };

  const change = (next: Partial<typeof filter>) => { generation.current += 1; setFilter(f => ({ ...f, ...next })); setData(null); setPages({}); setUnfiled(null); setSelection(null); setMatches(null); };
  const paging = focus ? pages[focus.space] : undefined;
  const loaded = focus ? shown?.nodes.filter(n => n.type === "item" && n.space_ids?.includes(focus.space)).length ?? 0 : 0;
  const answer = details && details.node === selection ? details : null;
  const current = answer?.value ?? null;
  const counts = data?.counts;
  const visible = shown?.nodes.filter(n => n.type !== "space" && (!focus || focus.mode !== "isolate" || n.space_ids?.includes(focus.space))) ?? [];

  const kinds = kindOptions(totals, filter.kind);
  const subjects = kinds.length > 0;
  const empty = data && data.counts.spaces ? emptyMessage({
    items: visible.filter(n => n.type === "item").length,
    filtered: Boolean(filter.content_type || filter.kind),
    isolated: focus?.mode === "isolate" ? spaces.find(s => s.space_id === focus.space)?.label ?? null : null,
  }) : null;

  async function showEvidence(itemNode: string, node: string) {
    const itemId = itemNode.slice("item:".length);
    await run(async token => setEvidence({ key: `${itemNode}|${node}`, value: await fetchUnifiedEvidence(token, itemId, node) }));
  }

  return <section className="w-full">
    <header><div className="flex flex-wrap items-baseline justify-between gap-2"><h1 className="text-3xl font-semibold">Brain</h1>{brainAiOffered && <Link href="/brain/settings" className="text-sm underline">AI processing</Link>}</div>
      <p className="mt-1 text-sm text-muted">{counts ? summary(counts) : "Your knowledge across every Space"}</p></header>
    <div className="mt-5 flex flex-wrap gap-2">
      <form className="flex min-w-52 flex-1 gap-2" onSubmit={e => { e.preventDefault(); if (query.trim()) void run(async token => setMatches((await searchUnifiedBrain(token, { q: query.trim(), ...filter })).nodes.filter(n => n.type !== "space"))); }}>
        <input aria-label="Search Brain" className="min-w-0 flex-1 rounded-xl border border-border bg-surface px-4 text-sm" placeholder={subjects ? "Find an item or subject…" : "Find an item by title or site…"} value={query} onChange={e => { setQuery(e.target.value); setMatches(null); }} />
        <button className={button} disabled={busy}>Search</button></form>
      <select aria-label="Content type" className={button} value={filter.content_type} onChange={e => change({ content_type: e.target.value })}><option value="">All content</option>{contentTypes.map(t => <option key={t} value={t}>{t}</option>)}</select>
      {kinds.length > 0 && <select aria-label="Node kind" className={button} value={filter.kind} onChange={e => change({ kind: e.target.value })}>{kinds.map(k => <option key={k.value} value={k.value}>{k.label}</option>)}</select>}
      <button className={button} disabled={busy} onClick={() => { setSelection(null); setFocus(null); setQuery(""); setMatches(null); setUnfiled(null); setFilter({ content_type: "", kind: "" }); fitted.current = ""; setRefresh(v => v + 1); }}>Reset</button>
    </div>
    {matches && <div className="mt-2 max-h-56 overflow-auto rounded-xl border border-border bg-surface p-2 text-sm" aria-live="polite">{matches.length ? matches.map(n => <button key={n.id} className="block w-full rounded-lg px-3 py-2 text-left hover:bg-accent-soft" onClick={() => select(n)}>{n.label} <span className="text-muted">· {n.type === "item" ? n.content_type : n.type}</span></button>) : <p className="p-2 text-muted">No matches in your Spaces. This looks at titles and sites; to look inside documents, use <Link href="/search" className="underline">Search</Link>.</p>}</div>}
    <div className="mt-3 flex flex-wrap items-center gap-2">
      {spaces.map(s => <span key={s.id} className="inline-flex overflow-hidden rounded-xl border border-border text-sm">
        <button className="px-3 py-1.5 hover:bg-accent-soft aria-pressed:bg-accent-soft" aria-pressed={focus?.space === s.space_id && focus?.mode === "highlight"} onClick={() => highlight(s.space_id!, "highlight")}>{s.label} <span className="text-muted">{s.item_count}</span></button>
        <button className="border-l border-border px-2 py-1.5 text-muted hover:bg-accent-soft aria-pressed:bg-accent-soft" aria-label={`Show only ${s.label}`} aria-pressed={focus?.space === s.space_id && focus?.mode === "isolate"} onClick={() => highlight(s.space_id!, "isolate")}>only</button>
      </span>)}
      {counts && counts.unfiled > 0 && <button className={button} aria-pressed={unfiled !== null} disabled={busy} onClick={() => { if (unfiled) setUnfiled(null); else void run(async token => setUnfiled(await fetchUnfiledBrain(token, { content_type: filter.content_type }))); }}>{counts.unfiled} not in a Space</button>}
      {unfiled?.cursor && <button className={button} disabled={busy} onClick={() => void run(async token => { const next = await fetchUnfiledBrain(token, { content_type: filter.content_type, cursor: unfiled.cursor }); setUnfiled(u => u && merge(u, next, next.cursor)); })}>More unfiled</button>}
    </div>
    {unfiled && <p className="mt-2 text-sm text-muted">Search finds text inside documents only for items in a Space.</p>}
    {focus && paging && <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted" aria-live="polite">
      Showing {Math.min(loaded, paging.total)} of {count(paging.total, "item")} in {spaces.find(s => s.space_id === focus.space)?.label}
      {paging.expanded && paging.cursor && <button className={button} disabled={busy} onClick={() => loadSpace(focus.space, paging.cursor, focus.mode)}>Load more</button>}
    </p>}
    {error && <p role="alert" className="mt-3 text-sm text-danger">{error} <button className="underline" onClick={() => setRefresh(v => v + 1)}>Retry</button></p>}
    <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="relative overflow-hidden rounded-2xl border border-border bg-surface">
        <div ref={host} aria-label="Interactive knowledge graph" className="h-[60dvh] min-h-80 w-full lg:h-[640px]" />
        {!data && !error && <div className="pointer-events-none absolute inset-0 grid place-items-center text-sm text-muted">Loading your Brain…</div>}
        {empty && <div className="absolute inset-x-0 top-6 flex flex-col items-center gap-2 px-4 text-center text-sm text-muted" role="status"><p>{empty}</p>
          {(filter.content_type || filter.kind) && <button className={button} onClick={() => change({ content_type: "", kind: "" })}>Clear filters</button>}</div>}
        {data && !data.counts.spaces && <div className="absolute inset-0 grid place-items-center text-sm text-muted"><Link href="/spaces" className="underline">Create a Space to get started</Link></div>}
        <div className="absolute bottom-4 left-4 flex gap-2">
          <button aria-label="Zoom in" className={button} onClick={() => { const cy = graph.current; if (cy) cy.zoom({ level: cy.zoom() * 1.3, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }); }}>+</button>
          <button aria-label="Zoom out" className={button} onClick={() => { const cy = graph.current; if (cy) cy.zoom({ level: cy.zoom() / 1.3, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }); }}>−</button>
          <button className={button} onClick={() => graph.current?.fit(undefined, 40)}>Fit</button></div>
      </div>
      <aside className="max-h-[640px] overflow-auto rounded-2xl border border-border bg-surface p-5">
        {!selection ? <><h2 className="text-sm font-semibold">Explore</h2><p className="mt-3 text-sm text-muted">Each large circle is a Space, linked to its items. Hollow circles are in more than one Space. {subjects ? "Select a node to see its connections and evidence." : "Select an item to see its details."}</p>{data?.truncated && <p className="mt-2 text-sm text-muted">Each Space starts with its newest items. Choose a Space to {subjects ? "see its subjects and " : ""}load older ones.</p>}</>
          : answer?.error ? <div role="alert"><p className="text-sm text-danger">Details could not be loaded. {answer.error}</p><button className={`${button} mt-3`} onClick={() => { setDetails(null); setAttempt(v => v + 1); }}>Try again</button></div>
          : !current ? <p className="text-sm text-muted" role="status">Loading details…</p> : <>
            <p className="text-xs font-semibold uppercase text-muted">{current.type === "item" ? current.content_type : current.type}</p>
            <h2 className="mt-1 break-words text-lg font-semibold">{current.label}</h2>
            <p className="mt-1 text-sm text-muted">{current.spaces.length ? current.spaces.map(s => s.name).join(" · ") : "Not in a Space"}</p>
            {current.type === "topic" && <p className="mt-2 text-xs text-muted">An early, untyped subject from one source. It is never merged with others.</p>}
            {current.description && <p className="mt-3 break-words text-sm">{current.description}</p>}
            {current.selections?.map(entry => <div key={entry.spaces.map(s => s.id).join()} className="mt-3">
              {current.selections!.length > 1 && <p className="text-xs font-semibold text-muted">In {entry.spaces.map(s => s.name).join(" · ")}</p>}
              {entry.text ? <p className="mt-1 break-words text-sm">{entry.text}</p> : <p className="mt-1 text-sm text-muted">No extracted text selected here.</p>}
              {entry.provenance_status && entry.provenance_status !== "verified" && <p className="mt-1 text-xs text-muted">Source not independently verified</p>}
              {web(entry.source_url) && <a className="text-sm underline" href={web(entry.source_url)!} target="_blank" rel="noopener noreferrer">Open original ↗</a>}
            </div>)}
            {web(current.source_url) ? <a className="mt-3 block text-sm underline" href={web(current.source_url)!} target="_blank" rel="noopener noreferrer">Open original ↗</a>
              : current.has_file && <button className={`${button} mt-3`} onClick={() => void run(async token => { const file = web((await fetchUploadedFileUrl(token, current.item_id!)).url); if (file) window.open(file, "_blank", "noopener,noreferrer"); })}>Open file ↗</button>}
            {current.type !== "item" && <button className={`${button} mt-3`} onClick={() => void run(async token => { const found = await fetchUnifiedNeighbors(token, current.id); setData(c => c && merge(c, found)); })}>Load all connections</button>}
            {subjects && <h3 className="mt-5 text-xs font-semibold text-muted">{current.type === "item" ? "Mentions" : "Mentioned by"}</h3>}
            {subjects && !current.connected.length && <p className="mt-2 text-sm text-muted">No connections.</p>}
            {current.connected.map(other => {
              const [item, node] = current.type === "item" ? [current.id, other.id] : [other.id, current.id];
              const open = evidence?.key === `${item}|${node}` ? evidence.value : null;
              return <div key={other.id} className="mt-2">
                <div className="flex items-center gap-2"><button className="min-w-0 flex-1 truncate text-left text-sm underline" onClick={() => select(other)}>{other.label}</button>
                  <button className="text-xs text-muted underline" onClick={() => open ? setEvidence(null) : void showEvidence(item, node)}>{open ? "hide" : "evidence"}</button></div>
                {open?.evidence.map(entry => <blockquote key={entry.result_id} className="mt-1 border-l-2 border-border pl-3 text-sm">
                  {entry.verified ? entry.quotes.map((q, i) => <p key={i} className="break-words">“{q.text}”</p>) : <p className="text-danger">This quote no longer matches its source, so it is not shown.</p>}
                  <p className="mt-1 text-xs text-muted">{entry.spaces.map(s => s.name).join(" · ")}{entry.provenance_status !== "verified" && " · source not independently verified"}</p>
                  {web(entry.source_url) && <a className="text-xs underline" href={web(entry.source_url)!} target="_blank" rel="noopener noreferrer">Source ↗</a>}
                </blockquote>)}
              </div>;
            })}
            {current.possibly_same.length > 0 && <><h3 className="mt-5 text-xs font-semibold text-muted">Possibly the same as (not merged)</h3>{current.possibly_same.map(n => <button key={n.id} className="mt-1 block text-sm underline" onClick={() => select(n)}>{n.label}</button>)}</>}
          </>}
        <div className="mt-6 max-h-56 overflow-auto border-t border-border pt-3"><h3 className="mb-2 text-xs font-semibold text-muted">On the canvas ({visible.length})</h3>
          {visible.slice(0, 300).map(n => <button key={n.id} aria-pressed={selection === n.id} className="block w-full truncate rounded-lg px-2 py-1.5 text-left text-sm hover:bg-accent-soft aria-pressed:bg-accent-soft" onClick={() => jump(n)}>{n.label} <span className="text-muted">· {n.type}</span></button>)}
          {visible.length > 300 && <p className="px-2 py-1 text-xs text-muted">Use search to find the rest.</p>}</div>
      </aside>
    </div>
  </section>;
}
