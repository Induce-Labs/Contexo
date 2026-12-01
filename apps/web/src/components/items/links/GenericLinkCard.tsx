import type { ItemResponse } from "@/lib/api";
import { isLowResIconServiceUrl, isSiteIconUrl, siteIconUrl } from "@/lib/site-icon";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { LinkMediaFrame } from "../shared/LinkMediaFrame";
import { genericLinkPreview } from "./link-preview";

export function GenericLinkCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const preview = genericLinkPreview(item);
  const formatBadge = itemFormatBadge(item);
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
      <li className="flex h-full min-w-0 list-none flex-col">
        <button
          type="button"
          onClick={() => onOpen(item)}
          className="relative flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
        >
          <LinkMediaFrame
            src={logoSrc}
            alt={title}
            badge={formatBadge}
            fit="logo"
            fallback={formatBadge || item.source_domain || "Link"}
          />
          <CardCaption>{title}</CardCaption>
        </button>
      </li>
    );
  }

  if (preview) {
    return (
      <li className="flex h-full min-w-0 list-none flex-col">
        <button
          type="button"
          onClick={() => onOpen(item)}
          className="relative flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
        >
          <LinkMediaFrame
            src={preview.thumbnail}
            alt={preview.title}
            badge={formatBadge}
            fallback={preview.title}
          />
          <CardCaption>{preview.title}</CardCaption>
        </button>
      </li>
    );
  }

  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="relative flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={null}
          alt={item.title || item.source_domain || "Link"}
          badge={formatBadge}
          fallback={formatBadge || item.source_domain || "Link"}
        />
        <CardCaption>{item.title || item.source_domain || "Untitled"}</CardCaption>
      </button>
    </li>
  );
}
