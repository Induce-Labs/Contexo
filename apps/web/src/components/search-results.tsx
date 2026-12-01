"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { searchSavedItems, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

function openItem(item: ItemResponse) {
  if (!item.source_url) {
    return;
  }
  window.open(item.source_url, "_blank", "noopener,noreferrer");
}

export function SearchResults() {
  const params = useSearchParams();
  const query = params.get("q")?.trim() ?? "";
  const [items, setItems] = useState<ItemResponse[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!query) {
      setItems([]);
      setStatus("");
      setBusy(false);
      return;
    }
    let cancelled = false;
    setBusy(true);
    setStatus("");
    getAccessJwt()
      .then((accessToken) => searchSavedItems(accessToken, query))
      .then((result) => {
        if (!cancelled) {
          setItems(result.items);
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setItems([]);
          setStatus(error instanceof Error ? error.message : "Search failed.");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setBusy(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [query]);

  return (
    <div className="mx-auto w-full max-w-5xl">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">
          Search
        </h1>
        <p className="mt-3 text-sm text-muted">
          {query ? `Results for “${query}”` : "Search titles, sites, and saved text."}
        </p>
      </header>

      {busy ? <p className="text-sm text-muted">Searching…</p> : null}
      {status ? (
        <p className="text-sm text-red-600" role="alert">
          {status}
        </p>
      ) : null}
      {!busy && query && !status && items.length === 0 ? (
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
