"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { navContext } from "@/lib/nav-context";
import { apiGet } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Rich = { text: string; href: string | null; bold: boolean; italic: boolean; strikethrough: boolean; underline: boolean; code: boolean };
type Block = { type: string; rich_text: Rich[]; checked?: boolean; attachment?: boolean; notion_id?: string; children?: Block[] };
type Page = { title: string; source_url: string | null; blocks: Block[]; properties: Record<string, string>; warning: string | null; children: { id: string; title: string; notion_id: string }[] };

function RichText({ parts }: { parts: Rich[] }) {
  return <>{parts.map((part, index) => { const style = { fontWeight: part.bold ? "bold" : undefined, fontStyle: part.italic ? "italic" : undefined, textDecoration: [part.underline ? "underline" : "", part.strikethrough ? "line-through" : ""].filter(Boolean).join(" ") || undefined }; const text = part.code ? <code>{part.text}</code> : part.text; return part.href && /^https?:\/\//i.test(part.href) ? <a key={index} href={part.href} target="_blank" rel="noopener noreferrer" className="underline" style={style}>{text}</a> : <span key={index} style={style}>{text}</span>; })}</>;
}
function Blocks({ blocks, source, pages, base }: { blocks: Block[]; source: string | null; pages: Page["children"]; base: string }) {
  return <div className="space-y-2">{blocks.map((block, index) => { const text = <RichText parts={block.rich_text || []} />; const child = pages.find(page => page.notion_id === block.notion_id); return <div key={index}>{block.type === "child_page" ? (child ? <Link href={`${base}/${child.id}`} className="block rounded-xl border border-border px-4 py-3 font-medium hover:bg-accent-soft">{child.title} →</Link> : null) : block.type === "heading_1" ? <h2 className="mt-6 text-2xl font-semibold">{text}</h2> : block.type === "heading_2" ? <h3 className="mt-5 text-xl font-semibold">{text}</h3> : block.type === "heading_3" ? <h4 className="mt-4 text-lg font-semibold">{text}</h4> : block.type === "bulleted_list_item" ? <p>• {text}</p> : block.type === "numbered_list_item" ? <p>• {text}</p> : block.type === "to_do" ? <p>{block.checked ? "☑" : "☐"} {text}</p> : block.type === "divider" ? <hr className="border-border" /> : <p className="whitespace-pre-wrap">{text}{block.attachment && source && <> <a className="underline" href={source} target="_blank" rel="noopener noreferrer">View attachment in Notion</a></>}</p>}{block.children && <div className="ml-5 mt-2 border-l border-border pl-4"><Blocks blocks={block.children} source={source} pages={pages} base={base} /></div>}</div>; })}</div>;
}
export function NotionPage({ itemId }: { itemId: string }) {
  const nav = navContext(usePathname());
  const base = nav.notionBase;
  const [page, setPage] = useState<Page | null>(null); const [error, setError] = useState("");
  useEffect(() => { let active = true; void (async () => { try { const data = await apiGet<Page>(`/notion/pages/${encodeURIComponent(itemId)}`, { accessToken: await getAccessJwt() }); if (active) setPage(data); } catch (cause) { if (active) setError(cause instanceof Error ? cause.message : "Could not load this page."); } })(); return () => { active = false; }; }, [itemId]);
  if (!page) return <p className="mx-auto max-w-4xl p-6 text-sm text-muted">{error || "Loading…"}</p>;
  return <main className="mx-auto max-w-4xl"><Link href={nav.backHref ?? "/categories/texts"} className="text-sm underline">← {nav.backLabel ?? "Texts"}</Link><h1 className="mt-5 text-4xl font-semibold">{page.title}</h1>{page.source_url && <a className="mt-3 inline-block text-sm underline" href={page.source_url} target="_blank" rel="noopener noreferrer">Open in Notion</a>}{page.warning && <p role="status" className="mt-4 rounded-xl border border-border p-3 text-sm">{page.warning}</p>}{Object.keys(page.properties).length > 0 && <dl className="my-6 space-y-2 text-sm">{Object.entries(page.properties).map(([name, value]) => <div key={name} className="flex gap-4"><dt className="w-32 shrink-0 text-muted">{name}</dt><dd>{value}</dd></div>)}</dl>}<div className="mt-6"><Blocks blocks={page.blocks} source={page.source_url} pages={page.children} base={base} /></div>{page.children.length > 0 && !JSON.stringify(page.blocks).includes("\"child_page\"") && <section className="mt-8 border-t border-border pt-5"><h2 className="font-semibold">Child pages</h2><ul className="mt-3 space-y-2">{page.children.map(child => <li key={child.id}><Link className="underline" href={`${base}/${child.id}`}>{child.title}</Link></li>)}</ul></section>}</main>;
}
