"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, fetchItemDetail, fetchUploadedFileUrl, type ItemDetail } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

const button = "rounded-xl border border-border bg-surface px-3 py-2 text-sm font-medium hover:border-foreground/20";

function Text({ title, text, truncated }: { title: string; text: string; truncated: boolean }) {
  return (
    <section className="mt-6">
      <h2 className="text-sm font-semibold text-foreground">{title}</h2>
      <p className="mt-2 whitespace-pre-wrap break-words rounded-2xl border border-border bg-surface p-4 text-sm leading-relaxed">
        {text}
      </p>
      {truncated ? <p className="mt-2 text-xs text-muted">Showing the beginning of a longer text.</p> : null}
    </section>
  );
}

/** One saved item, for results that have no web page to open. */
export function ItemDetailView({ itemId }: { itemId: string }) {
  const router = useRouter();
  const [detail, setDetail] = useState<ItemDetail | null>(null);
  const [error, setError] = useState("");
  const [fileError, setFileError] = useState("");

  const load = useCallback(
    () => getAccessJwt().then((token) => fetchItemDetail(token, itemId)).then(
      (value) => { setDetail(value); setError(""); },
      (reason: unknown) => setError(reason instanceof ApiError && [404, 422].includes(reason.status) ? "This item could not be found." : reason instanceof Error ? reason.message : "This item could not be loaded."),
    ),
    [itemId],
  );

  useEffect(() => { void load(); }, [load]);

  async function download() {
    setFileError("");
    try {
      const { url } = await fetchUploadedFileUrl(await getAccessJwt(), itemId);
      window.location.assign(url);
    } catch (reason) {
      setFileError(reason instanceof Error ? reason.message : "The file could not be opened.");
    }
  }

  const back = <button type="button" className={button} onClick={() => router.back()}>Back</button>;

  if (error) {
    return (
      <div>
        <p className="text-sm text-red-600" role="alert">{error}</p>
        <div className="mt-3 flex gap-2">
          {back}
          <button type="button" className={button} onClick={() => { setError(""); void load(); }}>Retry</button>
        </div>
      </div>
    );
  }
  if (!detail) return <p className="text-sm text-muted" role="status">Loading item…</p>;

  const { item, documents, saved_text: saved } = detail;
  return (
    <article className="w-full max-w-3xl">
      {back}
      <h1 className="mt-4 break-words text-3xl font-semibold tracking-tight text-foreground">
        {item.title?.trim() || item.source_domain || "Untitled"}
      </h1>
      <p className="mt-2 text-xs text-muted">
        {[item.content_type, item.source_section, item.source_domain, new Date(item.created_at).toLocaleDateString()].filter(Boolean).join(" · ")}
      </p>
      {detail.spaces.length ? (
        <p className="mt-2 text-sm text-muted">
          In{" "}
          {detail.spaces.map((space, index) => (
            <span key={space.id}>
              {index ? ", " : ""}
              <Link className="underline" href={`/spaces/${space.id}`}>{space.name}</Link>
            </span>
          ))}
        </p>
      ) : <p className="mt-2 text-sm text-muted">Not in a Collection.{item.content_type === "text" ? "" : " Search looks inside files and web pages only after you add them to one."} <Link className="underline" href="/spaces">Go to Collections</Link></p>}

      <div className="mt-4 flex flex-wrap gap-2">
        {detail.has_file ? <button type="button" className={button} onClick={() => void download()}>Download file</button> : null}
        {item.source_url?.startsWith("http") ? <a className={button} href={item.source_url} target="_blank" rel="noopener noreferrer">Open source</a> : null}
        {detail.preview_url ? <a className={button} href={detail.preview_url} target="_blank" rel="noopener noreferrer">Open image</a> : null}
      </div>
      {fileError ? <p className="mt-2 text-sm text-red-600" role="alert">{fileError}</p> : null}

      {saved ? <Text title="Saved text" {...saved} /> : null}
      {documents.map((document, index) => (
        <Text
          key={index}
          title={documents.length > 1 ? `Document text in ${document.space_names.join(", ")}` : "Document text"}
          text={document.text}
          truncated={document.truncated}
        />
      ))}
      {!saved && !documents.length ? (
        <p className="mt-6 text-sm text-muted">
          No text has been read from this item yet.
          {detail.spaces.length ? " This can take a few minutes." : ""}
        </p>
      ) : null}
    </article>
  );
}
