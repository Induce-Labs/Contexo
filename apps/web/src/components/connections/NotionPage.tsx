"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { navContext } from "@/lib/nav-context";
import { apiGet } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { UpdatesPanel } from "@/components/connections/UpdatesPanel";
import { useImportFinished } from "@/lib/use-import-finished";

type Rich = { text: string; href: string | null; bold: boolean; italic: boolean; strikethrough: boolean; underline: boolean; code: boolean };
type Block = { type: string; rich_text: Rich[]; checked?: boolean; attachment?: boolean; notion_id?: string; children?: Block[] };
type Page = { parent?: { id: string; title: string } | null; ancestors?: { id: string; title: string }[]; title: string; source_url: string | null; blocks: Block[]; properties: Record<string, string>; warning: string | null; children: { id: string; title: string; notion_id: string; snippet?: string; created_at?: string }[] };

function RichText({ parts }: { parts: Rich[] }) {
  return <>{parts.map((part, index) => { const style = { fontWeight: part.bold ? "bold" : undefined, fontStyle: part.italic ? "italic" : undefined, textDecoration: [part.underline ? "underline" : "", part.strikethrough ? "line-through" : ""].filter(Boolean).join(" ") || undefined }; const text = part.code ? <code>{part.text}</code> : part.text; return part.href && /^https?:\/\//i.test(part.href) ? <a key={index} href={part.href} target="_blank" rel="noopener noreferrer" className="underline" style={style}>{text}</a> : <span key={index} style={style}>{text}</span>; })}</>;
}
function Blocks({ blocks, source, pages, base }: { blocks: Block[]; source: string | null; pages: Page["children"]; base: string }) {
  return <div>{blocks.map((block, index) => { const text = <RichText parts={block.rich_text || []} />; return <div key={index}>{block.type === "child_page" ? null : block.type === "heading_1" ? <h2 className="pt-8 font-display text-2xl font-bold leading-8">{text}</h2> : block.type === "heading_2" ? <h3 className="pt-8 font-display text-xl font-bold leading-8">{text}</h3> : block.type === "heading_3" ? <h4 className="font-display text-lg font-bold leading-8">{text}</h4> : block.type === "bulleted_list_item" ? <p>• {text}</p> : block.type === "numbered_list_item" ? <p>• {text}</p> : block.type === "to_do" ? <p>{block.checked ? "☑" : "☐"} {text}</p> : block.type === "divider" ? <div className="h-8" aria-hidden /> : <p className="whitespace-pre-wrap">{text}{block.attachment && source && <> <a className="underline" href={source} target="_blank" rel="noopener noreferrer">View attachment in Notion</a></>}</p>}{block.children && <div className="ml-5 border-l-2 border-[color-mix(in_srgb,var(--fmt-notion)_45%,var(--border))] pl-4"><Blocks blocks={block.children} source={source} pages={pages} base={base} /></div>}</div>; })}</div>;
}
export function NotionPage({ itemId }: { itemId: string }) {
  const nav = navContext(usePathname());
  const base = nav.notionBase;
  const [page, setPage] = useState<Page | null>(null); const [error, setError] = useState(""); const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => { let active = true; void (async () => { try { const data = await apiGet<Page>(`/notion/pages/${encodeURIComponent(itemId)}`, { accessToken: await getAccessJwt() }); if (active) setPage(data); } catch (cause) { if (active) setError(cause instanceof Error ? cause.message : "Could not load this page."); } })(); return () => { active = false; }; }, [itemId, reloadKey]);
  useImportFinished(() => setReloadKey((key) => key + 1));
  if (!page) return <p className="w-full text-sm text-muted">{error || "Loading…"}</p>;
  const properties = Object.entries(page.properties).filter(([name, value]) => name.toLowerCase() !== "title" && value !== page.title);
  return <main className="w-full max-w-5xl">
    {/* Breadcrumb: where you came from, then each parent page, so you can jump to any level. */}
    <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1.5 text-sm text-muted md:pr-[360px]">
      <Link href={nav.backHref ?? "/categories/texts"} className="hover:text-foreground">{nav.backLabel ?? "Texts"}</Link>
      {(page.ancestors ?? (page.parent ? [page.parent] : [])).map((ancestor) => (
        <span key={ancestor.id} className="flex min-w-0 items-center gap-1.5">
          <span aria-hidden>›</span>
          <Link href={`${base}/${ancestor.id}`} className="max-w-[16rem] truncate hover:text-foreground">{ancestor.title}</Link>
        </span>
      ))}
      <span aria-hidden>›</span>
      <span aria-current="page" className="max-w-[16rem] truncate font-medium text-foreground">{page.title}</span>
    </nav>
    <h1 className="mt-5 text-[40px] font-bold leading-tight text-foreground">{page.title}</h1>
    {page.source_url && <a className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1.5 text-xs font-semibold hover:border-foreground/30" href={page.source_url} target="_blank" rel="noopener noreferrer">Open in Notion <span aria-hidden>↗</span></a>}
    {page.warning && <p role="status" className="mt-4 rounded-xl border border-border bg-surface p-3 text-sm text-muted">{page.warning}</p>}
    <UpdatesPanel itemId={itemId} />
    {properties.length > 0 && <dl className="my-6 space-y-2 text-sm">{properties.map(([name, value]) => <div key={name} className="flex gap-4"><dt className="w-32 shrink-0 text-muted">{name}</dt><dd>{value}</dd></div>)}</dl>}
    {page.children.length > 0 && <section className="mt-8" aria-labelledby="subpages-h">
      <h2 id="subpages-h" className="mb-3.5 text-xs font-bold uppercase tracking-[0.08em] text-muted">Subpages · {page.children.length}</h2>
      <div className="cx-grid">{page.children.map(child => <SubpageCard key={child.id} child={child} href={`${base}/${child.id}`} />)}</div>
    </section>}
    {page.blocks.some(block => block.type !== "child_page") ? (
      // Notebook sheet: 32px ruled lines with a margin line; every text row sits on a line.
      <article className="relative mt-8 overflow-hidden rounded-[22px] border border-border bg-surface py-8 pl-14 pr-8 text-[15px] leading-8 text-foreground shadow-[0_22px_40px_-30px_var(--card-shadow)] [background-image:repeating-linear-gradient(to_bottom,transparent_0_31px,var(--paper-line)_31px_32px)] [background-position:0_32px] [background-repeat:repeat-x]">
        <span className="absolute inset-y-0 left-10 w-px bg-[color-mix(in_srgb,var(--fmt-drive)_70%,transparent)]" aria-hidden />
        <Blocks blocks={page.blocks} source={page.source_url} pages={page.children} base={base} />
      </article>
    ) : !page.children.length ? <p className="mt-8 text-sm text-muted">This page has no text yet.</p> : null}
  </main>;
}

const SAVED_DATE = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "2-digit" });

/** Same box as a note card, in the subpage colour, so a page's subpages read like the contents of a folder. */
function SubpageCard({ child, href }: { child: Page["children"][number]; href: string }) {
  const created = child.created_at ? new Date(child.created_at) : null;
  return (
    <Link
      href={href}
      style={{ "--c": "var(--fmt-subpage)" } as React.CSSProperties}
      className="cx-glow relative flex min-h-[150px] flex-col gap-1.5 overflow-hidden rounded-[22px] border border-border bg-surface px-4 pb-3.5 pt-4 shadow-[0_22px_40px_-30px_var(--card-shadow)] transition-transform duration-300 hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background motion-reduce:transition-none motion-reduce:hover:translate-y-0"
    >
      <span className="relative line-clamp-2 pr-8 font-display text-base font-bold leading-tight text-foreground">{child.title || "Untitled"}</span>
      {child.snippet && child.snippet !== child.title ? <span className="cx-fade relative max-h-16 overflow-hidden text-xs leading-relaxed text-foreground/70">{child.snippet}</span> : null}
      <span className="relative mt-auto pt-1.5 text-[10px] font-extrabold uppercase tracking-[0.06em] text-muted">
        Subpage{created && !Number.isNaN(created.getTime()) ? ` · ${SAVED_DATE.format(created)}` : ""}
      </span>
      <span className="absolute right-3.5 top-3.5 grid h-6 w-6 rotate-6 place-items-center rounded-[8px] font-display text-[10px] font-extrabold shadow-[0_6px_12px_-6px_var(--card-shadow)]" style={{ background: "var(--c)", color: "var(--sticker-fg)" }} aria-hidden>N</span>
    </Link>
  );
}
