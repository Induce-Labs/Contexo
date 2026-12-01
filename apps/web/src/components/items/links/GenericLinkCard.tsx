import type { ItemResponse } from "@/lib/api";
import { isLowResIconServiceUrl, isSiteIconUrl, siteIconUrl } from "@/lib/site-icon";

import { LinkMediaFrame } from "../shared/LinkMediaFrame";
import { genericLinkPreview, instagramMediaBadge } from "./link-preview";

export function GenericLinkCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const preview = genericLinkPreview(item);
  const igBadge = instagramMediaBadge(item);
  const storedThumb = preview?.thumbnail ?? "";
  const storedIsPageImage = Boolean(preview) && !isSiteIconUrl(storedThumb);
  const storedSharpIcon =
    preview && isSiteIconUrl(storedThumb) && !isLowResIconServiceUrl(storedThumb)
      ? storedThumb
      : null;
  const logoSrc = storedSharpIcon
    ? storedSharpIcon
    : !storedIsPageImage
      ? siteIconUrl(item.source_domain, item.source_url)
      : null;

  if (logoSrc) {
    const title =
      preview?.title || item.title?.trim() || item.source_domain || "Link";
    return (
      <li className="min-w-0">
        <button
          type="button"
          onClick={() => onOpen(item)}
          className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
        >
          <LinkMediaFrame
            src={logoSrc}
            alt={title}
            badge={igBadge}
            fit="logo"
            fallback={igBadge || item.source_domain || "Link"}
          />
          <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
            {title}
          </p>
        </button>
      </li>
    );
  }

  if (preview) {
    return (
      <li className="min-w-0">
        <button
          type="button"
          onClick={() => onOpen(item)}
          className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
        >
          <LinkMediaFrame
            src={preview.thumbnail}
            alt={preview.title}
            badge={igBadge}
            fallback={preview.title}
          />
          <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
            {preview.title}
          </p>
        </button>
      </li>
    );
  }

  return (
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={null}
          alt={item.title || item.source_domain || "Link"}
          badge={igBadge}
          fallback={igBadge || item.source_domain || "Link"}
        />
        <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
          {item.title || item.source_domain || "Untitled"}
        </p>
      </button>
    </li>
  );
}
