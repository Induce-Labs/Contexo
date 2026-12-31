"use client";

import cytoscape, { type Core } from "cytoscape";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchItemDetail, fetchUnfiledBrain, fetchUnifiedBrain, fetchUnifiedEvidence, fetchUnifiedNeighbors, fetchUnifiedNode,
  fetchUploadedFileUrl, searchUnifiedBrain,
  type UnifiedDetails, type UnifiedEvidence, type UnifiedGraph, type UnifiedNode,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { brainAiOffered } from "@/lib/features";
import { layoutBrain } from "./layout";
import { ChooseSpacesDialog } from "@/components/spaces/ChooseSpacesDialog";
import { emptyMessage, kindOptions, summary, withTimeout, type KindCounts } from "./view-state";

const button = "rounded-full border border-border bg-surface px-4 py-2 text-sm font-medium hover:bg-accent-soft disabled:opacity-50 aria-pressed:bg-accent-soft";
const primary = "rounded-full bg-ink px-4 py-2 text-sm font-semibold text-on-ink disabled:opacity-50";
const tool = "min-w-9 rounded-full px-3 py-1.5 text-sm font-medium hover:bg-accent-soft aria-pressed:bg-accent-soft";
const floating = "border border-border bg-surface shadow-[0_2px_8px_rgba(17,17,17,0.06)]";
// One colour per Space, carried by its hub, its lines and the items only it holds. All read on both themes.
const spaceColors = ["#6d5ef0", "#0f9d8f", "#d6457f", "#3d9a47", "#b8860b", "#2f7fe0", "#e0631c", "#9b59b6"];
const message = (e: unknown) => e instanceof Error ? e.message : "Something went wrong.";
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const web = (url?: string | null) => url && /^https?:\/\//i.test(url) ? url : null;
// The number drawn inside a hub. A hub's one text label is its Space's name, underneath.
const badge = (n: number) => `data:image/svg+xml;utf8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="60" height="60"><text x="30" y="37" text-anchor="middle" font-family="system-ui,sans-serif" font-size="19" font-weight="700" fill="#fff">${n}</text></svg>`)}`;
// Zoom and pan that show these elements in the space the floating controls leave free. Narrow screens stack more of them.
function framed(cy: Core, elements: cytoscape.CollectionReturnValue) {
  const box = elements.boundingBox();
  const top = cy.width() < 500 ? 170 : 72, bottom = cy.width() < 700 ? 132 : 76, side = 28;
  const width = Math.max(100, cy.width() - 2 * side), height = Math.max(100, cy.height() - top - bottom);
  const zoom = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), width / box.w, height / box.h));
  return { zoom, pan: { x: cy.width() / 2 - zoom * (box.x1 + box.w / 2), y: top + height / 2 - zoom * (box.y1 + box.h / 2) } };
}
const dot = (color?: string) => <span aria-hidden="true" className="inline-block h-2.5 w-2.5 shrink-0 rounded-full bg-muted" style={color ? { backgroundColor: color } : undefined} />;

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
  const [listOpen, setListOpen] = useState(false);
  const [preview, setPreview] = useState<{ node: string; url: string } | null>(null);
  // Both belong to one node, so choosing another closes the chooser and drops the message.
  const [addingFor, setAddingFor] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ node: string; text: string } | null>(null);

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
        { selector: "node[type = 'hub']", style: { width: "data(size)", height: "data(size)", "background-color": "data(tint)", "border-width": 6, "border-color": "data(tint)", "border-opacity": 0.25, "background-image": "data(badge)", "background-fit": "contain", "font-size": "data(font)", "font-weight": "bold", "text-margin-y": 10, "text-max-width": "220px", "min-zoomed-font-size": 0, "text-background-color": color("--surface"), "text-background-opacity": 0.85, "text-background-padding": "4px", "text-background-shape": "roundrectangle" } },
        { selector: "node[type = 'region']", style: { width: "data(size)", height: "data(size)", shape: "ellipse", "background-color": color("--accent"), "background-opacity": 0.06, "border-width": 1, "border-style": "dashed", "font-size": "data(font)", "text-valign": "top", "text-margin-y": -6, "text-max-width": "data(size)", "min-zoomed-font-size": 0, "z-index-compare": "manual", "z-index": 0, events: "no" } },
        { selector: "edge", style: { width: 1, "line-color": color("--muted"), opacity: 0.45, "curve-style": "haystack" } },
        { selector: "edge[tint]", style: { width: 1.5, "line-color": "data(tint)", opacity: 0.55 } },
        // Subjects stay off the map unless their kind is chosen, or one is opened from the card or list.
        { selector: "node[?off]", style: { display: "none" } },
        { selector: ".muted", style: { opacity: 0.12 } },
        { selector: ".active", style: { display: "element", "border-color": color("--foreground"), "border-width": 3, "min-zoomed-font-size": 0 } },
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
        return { group: "nodes" as const, selectable: false, position: { x: r.x, y: r.y }, data: { id: hub.id, type: "hub", badge: badge(hub.item_count ?? 0), label: hub.label, tint: tints.get(hub.id), size, font: Math.max(15, r.radius / 14) } };
      }),
      ...(patch ? [{ group: "nodes" as const, selectable: false, position: { x: patch.x, y: patch.y }, data: { id: "unfiled", type: "region", label: "Unfiled", size: patch.radius * 2, font: Math.max(24, patch.radius / 5) } }] : []),
      ...shown.nodes.filter(n => n.type !== "space").map(n => {
        const shared = (n.space_ids?.length ?? 0) > 1;
        const tint = n.type === "item" && !shared && n.space_ids?.length ? tints.get(`space:${n.space_ids[0]}`) : undefined;
        const off = n.type !== "item" && filter.kind !== n.type;
        return { group: "nodes" as const, data: { ...n, off, shared: n.type === "item" && shared, ...(tint && { tint }) }, position: { ...positions.get(n.id)! } };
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
    if (fitted.current !== key && cy.nodes().length) { cy.viewport(framed(cy, cy.elements())); fitted.current = key; }
    const fit = pendingFit.current;
    if (!fit) return;
    pendingFit.current = null;
    // A frame later, so a Space that grew is measured at its new size; anything still moving is stopped.
    requestAnimationFrame(() => {
      const hub = cy.destroyed() ? null : cy.getElementById(`space:${fit.space}`);
      if (hub?.length) cy.stop(true).animate(framed(cy, fit.mode === "isolate" ? cy.elements(":visible") : hub.closedNeighborhood()), { duration: 300 });
    });
  }, [shown, filter.kind]);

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
      // What a search found stays lit and comes into view until the search is changed or cleared.
      if (matches?.length && !selection) {
        const ids = new Set(matches.map(n => n.id));
        const hits = cy.nodes().filter(n => ids.has(n.id()));
        if (hits.length) {
          cy.elements().addClass("muted");
          hits.removeClass("muted").addClass("active");
          cy.stop(true).animate(framed(cy, hits.closedNeighborhood()), { duration: 300 });
        }
      }
      const node = selection ? cy.getElementById(selection) : null;
      if (node?.length) {
        const around = node.closedNeighborhood();
        cy.elements("[type != 'region'][type != 'hub']").difference(around).addClass("muted");
        around.removeClass("muted");
        node.addClass("active");
      }
    });
  }, [shown, focus, selection, matches]);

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

  // The details card covers the right of the map, so a node chosen under it is brought out.
  useEffect(() => {
    const cy = graph.current;
    const node = selection ? cy?.getElementById(selection) : null;
    if (!cy || !node?.length || cy.width() < 700) return;
    const hidden = node.renderedPosition().x - (cy.width() - 380);
    if (hidden > 0) cy.animate({ panBy: { x: -hidden, y: 0 } }, { duration: 250 });
  }, [selection]);

  // Images show themselves in the card; other kinds have no picture to show.
  useEffect(() => {
    const value = details?.node === selection ? details?.value : null;
    if (!selection || value?.type !== "item" || value.content_type !== "image" || !value.has_file) return;
    let active = true;
    void getAccessJwt().then(token => fetchItemDetail(token, value.item_id!))
      .then(found => { if (active && web(found.preview_url)) setPreview({ node: selection, url: found.preview_url! }); })
      .catch(() => { /* the card works without its picture */ });
    return () => { active = false; };
  }, [details, selection]);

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
      if (cy && hub?.length) cy.animate(framed(cy, mode === "isolate" ? cy.elements(":visible") : hub.closedNeighborhood()), { duration: 300 });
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

  const colourOf = (spaceId: string) => { const i = spaces.findIndex(n => n.space_id === spaceId); return i < 0 ? undefined : spaceColors[i % spaceColors.length]; };
  const panel = Boolean(selection) || listOpen;
  const chosen = current?.type === "item" ? current : null;
  // A few neighbours from the Space being looked at, so the next item is one click away.
  const home = chosen ? chosen.spaces.find(s => s.id === focus?.space) ?? chosen.spaces[0] : undefined;
  const nearby = chosen && home ? visible.filter(n => n.type === "item" && n.id !== selection && n.space_ids?.includes(home.id)).slice(0, 3) : [];
  const zoom = (by: number) => { const cy = graph.current; if (cy) cy.zoom({ level: cy.zoom() * by, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }); };

  return <section data-full-bleed className="relative -mx-5 -mb-8 h-[calc(100dvh-10.5rem)] min-h-[420px] overflow-hidden md:-mx-8 md:h-[calc(100dvh-1.5rem)]">
    {/* The graph library sets its container to position: relative, so the positioning is on a wrapper. */}
    <div className="cx-brain-canvas absolute inset-0"><div ref={host} aria-label="Interactive knowledge graph" className="h-full w-full" /></div>
    {!data && !error && <div className="pointer-events-none absolute inset-0 grid place-items-center text-sm text-muted">Loading your Brain…</div>}
    {empty && <div className="pointer-events-none absolute inset-x-0 top-1/3 flex flex-col items-center gap-2 px-4 text-center text-sm text-muted" role="status"><p>{empty}</p>
      {(filter.content_type || filter.kind) && <button className={`${button} pointer-events-auto`} onClick={() => change({ content_type: "", kind: "" })}>Clear filters</button>}</div>}
    {data && !data.counts.spaces && <div className="pointer-events-none absolute inset-0 grid place-items-center text-sm text-muted"><Link href="/spaces" className="pointer-events-auto underline">Create a collection to get started</Link></div>}

    <div className={`pointer-events-none absolute inset-x-0 top-0 z-10 flex flex-col items-start gap-2 px-5 md:px-8 md:pr-[360px]`}>
      <div className="pointer-events-auto flex w-full flex-wrap items-center gap-2">
        <header className="mr-2"><h1 className="text-2xl font-semibold">Brain</h1>
          <p className="text-xs text-muted">{counts ? summary(counts) : "Your knowledge across every Collection"}</p></header>
        <form className={`flex h-11 min-w-52 max-w-md flex-1 items-center gap-1 rounded-full p-1 focus-within:ring-2 focus-within:ring-ink ${floating}`} onSubmit={e => { e.preventDefault(); if (query.trim()) void run(async token => {
            const q = query.trim().toLowerCase();
            const found = (await searchUnifiedBrain(token, { q: query.trim(), ...filter })).nodes.filter(n => n.type !== "space");
            setSelection(null); setFocus(null);
            setMatches([...spaces.filter(n => n.label.toLowerCase().includes(q)), ...found]);
          }); }}>
          <input aria-label="Search Brain" className="h-full min-w-0 flex-1 bg-transparent px-3 text-sm outline-none" placeholder={subjects ? "Find an item or subject…" : "Find an item by title or site…"} value={query} onChange={e => { setQuery(e.target.value); setMatches(null); }} />
          <button className={`${primary} h-full !py-0`} disabled={busy}>Search</button></form>
        <button className={`${button} h-11`} disabled={busy} onClick={() => { setSelection(null); setListOpen(false); setFocus(null); setQuery(""); setMatches(null); setUnfiled(null); setFilter({ content_type: "", kind: "" }); fitted.current = ""; setRefresh(v => v + 1); }}>Reset</button>
        {brainAiOffered && <Link href="/brain/settings" className="text-sm underline">AI processing</Link>}
      </div>
      {matches && <div className={`pointer-events-auto max-h-56 w-full max-w-md overflow-auto rounded-xl p-2 text-sm ${floating}`} aria-live="polite">{matches.length ? matches.map(n => <button key={n.id} className="block w-full rounded-lg px-3 py-2 text-left hover:bg-accent-soft" onClick={() => { if (n.type === "space") { setFocus({ space: n.space_id!, mode: "highlight" }); pendingFit.current = { space: n.space_id!, mode: "highlight" }; setData(c => c && { ...c }); } else select(n); setMatches(null); }}>{n.label} <span className="text-muted">· {n.type === "item" ? n.content_type : n.type === "space" ? "collection" : n.type}</span></button>) : <p className="p-2 text-muted">No matches in your Collections. This looks at titles and sites; to look inside documents, use <Link href="/search" className="underline">Search</Link>.</p>}</div>}
      {unfiled && <p className="text-xs text-muted">Search finds text inside documents only for items in a Collection.</p>}
      {focus && paging && <p className="pointer-events-auto flex flex-wrap items-center gap-2 text-sm text-muted" aria-live="polite">
        Showing {Math.min(loaded, paging.total)} of {count(paging.total, "item")} in {spaces.find(s => s.space_id === focus.space)?.label}
        {paging.expanded && paging.cursor && <button className={button} disabled={busy} onClick={() => loadSpace(focus.space, paging.cursor, focus.mode)}>Load more</button>}
      </p>}
      {data?.truncated && !focus && <p className="text-xs text-muted">Each Collection starts with its newest items. Choose a Collection to load older ones.</p>}
      {error && <p role="alert" className={`pointer-events-auto rounded-xl px-3 py-2 text-sm text-danger ${floating}`}>{error} <button className="underline" onClick={() => setRefresh(v => v + 1)}>Retry</button></p>}
    </div>

    <div className="pointer-events-none absolute bottom-3 left-5 right-5 z-10 md:left-8 md:right-[300px]">
      {spaces.length > 0 && <div className={`pointer-events-auto flex w-fit max-w-full gap-1 overflow-x-auto rounded-full p-1.5 text-sm ${floating}`} aria-label="Collections">
        {spaces.map(s => { const on = focus?.space === s.space_id; return <span key={s.id} className={`flex shrink-0 items-center rounded-full ${on ? "bg-accent-soft" : ""}`}>
          <button className="flex items-center gap-2 whitespace-nowrap rounded-full px-3 py-1.5 font-medium hover:bg-accent-soft" aria-pressed={on && focus?.mode === "highlight"} onClick={() => highlight(s.space_id!, "highlight")}>{dot(colourOf(s.space_id!))}{s.label} <span className="font-normal text-muted">{s.item_count}</span></button>
          {on && <button className="mr-1 rounded-lg border border-border px-2 py-1 text-xs text-muted aria-pressed:bg-surface aria-pressed:text-foreground" aria-label={`Show only ${s.label}`} aria-pressed={focus?.mode === "isolate"} onClick={() => highlight(s.space_id!, "isolate")}>only</button>}
        </span>; })}
        {counts && counts.unfiled > 0 && <button className="flex shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-3 py-2 font-semibold text-muted hover:bg-accent-soft aria-pressed:bg-accent-soft" aria-pressed={unfiled !== null} disabled={busy} onClick={() => { if (unfiled) setUnfiled(null); else void run(async token => setUnfiled(await fetchUnfiledBrain(token, { content_type: filter.content_type }))); }}>{dot()}Not in a Collection {counts.unfiled}</button>}
        {unfiled?.cursor && <button className="shrink-0 whitespace-nowrap rounded-xl px-3 py-2 underline" disabled={busy} onClick={() => void run(async token => { const next = await fetchUnfiledBrain(token, { content_type: filter.content_type, cursor: unfiled.cursor }); setUnfiled(u => u && merge(u, next, next.cursor)); })}>More unfiled</button>}
      </div>}
    </div>

    <div className={`absolute bottom-20 right-5 z-10 flex gap-0.5 rounded-full p-1.5 md:bottom-3 ${floating}`}>
      <button aria-label="Zoom in" className={tool} onClick={() => zoom(1.3)}>+</button>
      <button aria-label="Zoom out" className={tool} onClick={() => zoom(1 / 1.3)}>−</button>
      <button className={tool} onClick={() => { const cy = graph.current; if (cy) cy.viewport(framed(cy, cy.elements(":visible"))); }}>Fit</button>
      <button className={tool} aria-pressed={listOpen && !selection} onClick={() => { setListOpen(selection ? true : !listOpen); setSelection(null); }}>List</button>
    </div>

    {panel && <aside className={`absolute inset-x-3 bottom-[8.5rem] z-20 max-h-[55%] overflow-auto rounded-2xl p-5 md:inset-x-auto md:bottom-16 md:right-5 md:top-16 md:max-h-none md:w-[320px] ${floating}`}>
      <button aria-label="Close panel" className="float-right -mr-2 -mt-2 rounded-lg px-3 py-1 text-xl text-muted hover:bg-accent-soft" onClick={() => { setSelection(null); setListOpen(false); }}>×</button>
      {!selection ? <>
        <h2 className="text-sm font-semibold">On the map ({visible.length})</h2>
        <p className="mt-2 text-sm text-muted">Each large circle is a Collection, linked to its items. Hollow circles are in more than one Collection.</p>
        <div className="mt-3">{visible.slice(0, 300).map(n => <button key={n.id} className="block w-full truncate rounded-lg px-2 py-1.5 text-left text-sm hover:bg-accent-soft" onClick={() => jump(n)}>{n.label} <span className="text-muted">· {n.type === "item" ? n.content_type : n.type}</span></button>)}
          {visible.length > 300 && <p className="px-2 py-1 text-xs text-muted">Use search to find the rest.</p>}</div>
      </>
          : answer?.error ? <div role="alert"><p className="text-sm text-danger">Details could not be loaded. {answer.error}</p><button className={`${button} mt-3`} onClick={() => { setDetails(null); setAttempt(v => v + 1); }}>Try again</button></div>
          : !current ? <p className="text-sm text-muted" role="status">Loading details…</p> : <>
            {/* eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL, which the image optimiser cannot cache */}
            {preview?.node === selection && <img src={preview.url} alt={current.label} className="clear-both mb-3 max-h-44 w-full rounded-xl bg-accent-soft object-contain" />}
            <p className="text-xs font-semibold uppercase text-muted">{current.type === "item" ? current.content_type : current.type}</p>
            <h2 className="mt-1 break-words text-lg font-semibold">{current.label}</h2>
            <div className="mt-2 flex flex-wrap gap-1.5">{current.spaces.length ? current.spaces.map(s => <Link key={s.id} href={`/spaces/${s.id}`} className="inline-flex items-center gap-1.5 rounded-full bg-accent-soft px-2.5 py-1 text-xs font-semibold">{dot(colourOf(s.id))}{s.name}</Link>) : <span className="text-sm text-muted">Not in a Collection</span>}</div>
            {current.type === "topic" && <p className="mt-2 text-xs text-muted">An early, untyped subject from one source. It is never merged with others.</p>}
            {current.description && <p className="mt-3 break-words text-sm">{current.description}</p>}
            {current.selections?.map(entry => <div key={entry.spaces.map(s => s.id).join()} className="mt-3">
              {current.selections!.length > 1 && <p className="text-xs font-semibold text-muted">In {entry.spaces.map(s => s.name).join(" · ")}</p>}
              {entry.text ? <p className="mt-1 break-words text-sm">{entry.text}</p> : <p className="mt-1 text-sm text-muted">No extracted text selected here.</p>}
              {entry.provenance_status && entry.provenance_status !== "verified" && <p className="mt-1 text-xs text-muted">Source not independently verified</p>}
              {web(entry.source_url) && <a className="text-sm underline" href={web(entry.source_url)!} target="_blank" rel="noopener noreferrer">Open original ↗</a>}
            </div>)}
            {web(current.source_url) ? <a className="mt-3 block text-sm underline" href={web(current.source_url)!} target="_blank" rel="noopener noreferrer">Open original ↗</a>
              : current.has_file && <button className={`${primary} mt-3`} onClick={() => void run(async token => { const file = web((await fetchUploadedFileUrl(token, current.item_id!)).url); if (file) window.open(file, "_blank", "noopener,noreferrer"); })}>Open file ↗</button>}
            {current.type === "item" && <div className="relative mt-3">
              <button className={button} onClick={() => { setNotice(null); setAddingFor(selection); }}>Add to Collection</button>
              {addingFor === selection && <ChooseSpacesDialog itemId={current.item_id!} onClose={() => setAddingFor(null)} onAdded={added => { setNotice({ node: selection, text: added }); setRefresh(v => v + 1); setAttempt(v => v + 1); }} />}
              {notice?.node === selection && <p className="mt-2 text-xs text-muted" role="status">{notice.text}</p>}
              {addingFor === selection && <div className="h-56" />}
            </div>}
            {nearby.length > 0 && <div className="mt-4 border-t border-border pt-3"><h3 className="mb-1 text-xs font-semibold text-muted">Also in {home!.name}</h3>
              {nearby.map(n => <button key={n.id} className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-accent-soft" onClick={() => jump(n)}><span className="truncate">{n.label}</span><span className="shrink-0 text-xs text-muted">{n.content_type}</span></button>)}</div>}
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
    </aside>}
  </section>;
}
