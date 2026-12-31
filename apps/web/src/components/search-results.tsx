"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { searchSavedItems, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { searchResultTarget } from "@/lib/search-result-target";

export function SearchResults() {
  const router = useRouter();
  const params = useSearchParams();
  const query = params.get("q")?.trim() ?? "";
  // The answer to one request; anything else is still loading.
  const [answer, setAnswer] = useState<{ key: string; items: ItemResponse[]; error: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const key = `${attempt}:${query}`;

  useEffect(() => {
    if (!query) return;
    let cancelled = false;
    getAccessJwt()
      .then((accessToken) => searchSavedItems(accessToken, query))
      .then(
        (result) => { if (!cancelled) setAnswer({ key, items: result.items, error: "" }); },
        (error: unknown) => {
          if (!cancelled) setAnswer({ key, items: [], error: error instanceof Error ? error.message : "Search failed." });
        },
      );
    return () => {
      cancelled = true;
    };
  }, [key, query]);

  const current = query && answer?.key === key ? answer : null;
  const items = current?.items ?? [];

  function openItem(item: ItemResponse) {
    const target = searchResultTarget(item);
    if (target.external) window.open(target.href, "_blank", "noopener,noreferrer");
    else router.push(target.href);
  }

  return (
    <div className="w-full">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">
          Search
        </h1>
        <p className="mt-3 text-sm text-muted">
          {query ? `Results for “${query}”` : "Search titles, sites, saved text, and documents in your Collections."}
        </p>
        <p className="mt-1 text-xs text-muted">
          Text inside files and web pages is searched only for items you have added to a{" "}
          <Link href="/spaces" className="underline">Collection</Link>.
        </p>
      </header>

      {query && !current ? <p className="text-sm text-muted" role="status">Searching…</p> : null}
      {current?.error ? (
        <p className="text-sm text-red-600" role="alert">
          {current.error}{" "}
          <button type="button" className="underline" onClick={() => setAttempt((value) => value + 1)}>Retry</button>
        </p>
      ) : null}
      {current && !current.error && items.length === 0 ? (
        <p className="text-sm text-muted">No saved items match that search.</p>
      ) : null}
      {!query ? (
        <p className="text-sm text-muted">
          Type in the header search box. Matching items appear as you type. Clear the box to go back.
        </p>
      ) : null}

      {items.length > 0 ? (
        <ul className="mt-5 flex flex-col gap-3">
          {items.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                onClick={() => openItem(item)}
                className="flex w-full flex-col rounded-2xl border border-border bg-surface px-4 py-3 text-left hover:border-foreground/20"
              >
                <span className="text-sm font-semibold text-foreground">
                  {item.title?.trim() || item.source_domain || "Untitled"}
                </span>
                <span className="mt-1 text-xs text-muted">
                  {[item.content_type, item.source_section, item.source_domain].filter(Boolean).join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
