/** Longer tags are skipped. An icon address is far shorter; only inline image data gets this long. */
const MAX_TAG = 8 * 1024;
const MAX_TAGS = 1000;

/** `<link …>` tags, found in one pass over the page. Work grows with its length, whatever it contains. */
function* linkTags(html: string): Generator<string> {
  const start = /<link\b/gi;
  for (let found = 0; found < MAX_TAGS; found += 1) {
    const match = start.exec(html);
    if (!match) return;
    const end = html.indexOf(">", start.lastIndex);
    // Nothing after this point is closed either.
    if (end === -1) return;
    start.lastIndex = end + 1;
    if (end - match.index <= MAX_TAG) yield html.slice(match.index, end + 1);
  }
}

function attr(tag: string, name: string): string | null {
  const match = tag.match(new RegExp(`(?<![\\w:.-])${name}\\s*=\\s*("([^"]*)"|'([^']*)')`, "i"));
  return match?.[2] ?? match?.[3] ?? null;
}

/** The best https icon a page names in its `<link>` tags. */
export function bestIconUrl(html: string, base: URL): URL | null {
  let best: { url: URL; score: number } | null = null;
  for (const tag of linkTags(html)) {
    const rel = (attr(tag, "rel") || "").toLowerCase();
    if (rel.includes("mask-icon")) {
      continue;
    }
    const tokens = rel.split(/\s+/);
    const isIcon =
      tokens.includes("icon") ||
      tokens.includes("apple-touch-icon") ||
      tokens.includes("apple-touch-icon-precomposed") ||
      tokens.includes("fluid-icon");
    if (!isIcon) {
      continue;
    }
    const href = attr(tag, "href")?.trim();
    if (!href) {
      continue;
    }
    let icon: URL;
    try {
      icon = new URL(href, base);
    } catch {
      continue;
    }
    if (icon.protocol !== "https:") {
      continue;
    }
    const type = (attr(tag, "type") || "").toLowerCase();
    const sizes = attr(tag, "sizes") || "";
    const parsed = sizes
      .split(/\s+/)
      .map((part) => Number.parseInt(part, 10))
      .filter((size) => Number.isFinite(size) && size > 0);
    const size = parsed.reduce((largest, value) => Math.max(largest, value), 0);
    let score = size;
    if (type.includes("svg") || icon.pathname.toLowerCase().endsWith(".svg")) {
      score += 1000;
    }
    if (rel.includes("apple-touch-icon")) {
      score += 180;
    }
    if (rel.includes("fluid-icon")) {
      score += 400;
    }
    if (!best || score > best.score) {
      best = { url: icon, score };
    }
  }
  return best?.url ?? null;
}
