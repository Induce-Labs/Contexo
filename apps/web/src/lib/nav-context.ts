/** Where a folder/Notion view was opened from, so navigation stays there instead of jumping into Collection. */
export function navContext(pathname: string): { backHref: string | null; backLabel: string | null; notionBase: string } {
  if (pathname.startsWith("/recents")) return { backHref: "/recents", backLabel: "Added Items", notionBase: "/recents/notion" };
  const space = pathname.match(/^\/spaces\/([^/]+)/);
  if (space) return { backHref: `/spaces/${space[1]}`, backLabel: "Collection", notionBase: `/spaces/${space[1]}/notion` };
  return { backHref: null, backLabel: null, notionBase: "/notion" };
}
