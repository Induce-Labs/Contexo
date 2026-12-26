/** Where a search result leads: its web page, or the item's own view when it has none. */
export function searchResultTarget(item: { id: string; source_url: string | null }): { href: string; external: boolean } {
  const url = item.source_url?.trim() ?? "";
  if (/^https?:\/\//i.test(url)) return { href: url, external: true };
  return { href: `/search/items/${encodeURIComponent(item.id)}`, external: false };
}
