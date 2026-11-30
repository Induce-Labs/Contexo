import type { ItemResponse } from "@/lib/api";
import {
  displayImageSrc,
  filenameFromUrl,
  formatImageBadgeFromUrl,
  getImageUrl,
} from "@/lib/item-fields";

export function ImageCard({
  item,
  onOpen,
  downloading,
  onDownload,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  downloading?: boolean;
  onDownload: (item: ItemResponse) => void;
}) {
  const imageUrl = getImageUrl(item);
  if (!imageUrl) {
    return null;
  }
  const badge = formatImageBadgeFromUrl(imageUrl);

  return (
    <li className="min-w-0">
      <article
        className="group relative overflow-hidden rounded-xl bg-[#ececec]"
        style={{ aspectRatio: "4 / 3" }}
      >
        <button
          type="button"
          onClick={() => onOpen(item)}
          className="absolute inset-0 block h-full w-full text-left"
        >
          {/* eslint-disable-next-line @next/next/no-img-element -- remote saved URLs */}
          <img
            src={displayImageSrc(imageUrl)}
            alt={item.title || "Saved image"}
            className="h-full w-full object-cover"
            loading="lazy"
            referrerPolicy="no-referrer"
          />
          <div
            className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-black/65 to-transparent"
            aria-hidden={true}
          />
          {badge ? (
            <span className="absolute left-2.5 top-2.5 rounded-md bg-black/45 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-white">
              {badge}
            </span>
          ) : null}
          <div className="absolute inset-x-0 bottom-0 p-3 pr-16">
            <p className="truncate text-sm font-semibold text-white">{item.title || "Untitled"}</p>
            <p className="mt-0.5 truncate text-xs text-white/75">
              {item.source_domain || item.content_type}
            </p>
          </div>
        </button>
        <button
          type="button"
          className="absolute bottom-2.5 right-2.5 z-10 rounded-md bg-black/45 px-2 py-1 text-[10px] font-semibold text-white transition-colors hover:bg-black/60 disabled:opacity-60"
          disabled={downloading}
          onClick={() => onDownload(item)}
        >
          {downloading ? "…" : "Download"}
        </button>
      </article>
    </li>
  );
}

export function imageDownloadUrl(item: ItemResponse): string | null {
  return getImageUrl(item) || item.source_url;
}

export { filenameFromUrl };
