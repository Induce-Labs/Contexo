"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchSpaces, type SpaceResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

export function SpacesList() {
  const [items, setItems] = useState<SpaceResponse[]>([]); const [error, setError] = useState(""); const [loading, setLoading] = useState(true);
  useEffect(() => { let alive = true; void getAccessJwt().then(fetchSpaces).then(r => { if (alive) setItems(r.items); }).catch(e => { if (alive) setError(e instanceof Error ? e.message : "Could not load Spaces."); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, []);
  if (loading) return <p className="text-sm text-muted">Loading Spaces…</p>;
  if (error) return <p role="alert" className="text-sm text-muted">{error}</p>;
  if (!items.length) return <div className="rounded-2xl border border-dashed border-border p-10 text-center"><p className="font-medium">Your Spaces will appear here</p><p className="mt-2 text-sm text-muted">Create a Space to collect items for a project or goal.</p></div>;
  return <div className="grid gap-4 sm:grid-cols-2">{items.map(space => <Link key={space.id} href={`/spaces/${space.id}`} className="rounded-2xl border border-border p-5 transition hover:border-foreground/30"><h2 className="font-semibold">{space.name}</h2><p className="mt-2 line-clamp-2 min-h-5 text-sm text-muted">{space.description || "No description"}</p><p className="mt-4 text-xs text-muted">{space.item_count} {space.item_count === 1 ? "item" : "items"}</p></Link>)}</div>;
}
