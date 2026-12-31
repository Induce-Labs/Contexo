"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchSpaces, type SpaceResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { brainAiOffered } from "@/lib/features";

export function BrainSpaces() {
  const [spaces, setSpaces] = useState<SpaceResponse[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    void getAccessJwt().then(fetchSpaces).then(result => { if (active) setSpaces(result.items); })
      .catch(e => { if (active) setError(String(e.message || e)); });
    return () => { active = false; };
  }, []);
  return <section><h1 className="text-3xl font-semibold">Brain</h1><p className="mt-2 text-sm text-muted">Explore the knowledge in a Collection.{brainAiOffered && <> <Link href="/brain/settings" className="underline">AI processing</Link></>}</p>
    {error ? <p role="alert" className="mt-6 text-danger">{error}</p> : !spaces ? <p className="mt-6 text-muted">Loading Collections…</p> : !spaces.length ? <Link href="/spaces" className="mt-6 block underline">Create a collection to get started</Link> :
      <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{spaces.map(space => <Link key={space.id} href={`/brain/${space.id}`} className="rounded-2xl border border-border bg-surface p-5 hover:border-accent"><h2 className="font-semibold">{space.name}</h2><p className="mt-2 text-sm text-muted">{space.item_count} {space.item_count === 1 ? "item" : "items"}</p><p className="mt-4 text-sm">Explore graph →</p></Link>)}</div>}
  </section>;
}
