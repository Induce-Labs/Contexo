// Decisions the Brain screen makes about what to offer and what to say, kept apart so they can be tested.

const KINDS = [
  { value: "concept", label: "Concepts", count: "concepts" },
  { value: "entity", label: "Entities", count: "entities" },
  { value: "topic", label: "Topics", count: "topics" },
] as const;

export type KindCounts = { concepts: number; entities: number; topics: number };

/**
 * The node-kind filter offers only kinds this Brain actually has, so no choice leads to an empty canvas.
 * Returns nothing when there is no subject of any kind, because "items only" would then change nothing.
 */
export function kindOptions(counts: KindCounts | null, selected: string): { value: string; label: string }[] {
  const present = KINDS.filter(kind => kind.value === selected || (counts?.[kind.count] ?? 0) > 0);
  if (!present.length) return [];
  return [{ value: "", label: "Everything" }, { value: "item", label: "Items only" },
    ...present.map(({ value, label }) => ({ value, label }))];
}

/** The totals line. Kinds of subject this Brain does not have are left out rather than shown as zero. */
export function summary(counts: KindCounts & { spaces: number; items: number }): string {
  const part = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  return [part(counts.spaces, "Collection"), part(counts.items, "item"),
    counts.concepts ? part(counts.concepts, "concept") : "", counts.entities ? part(counts.entities, "entity", "entities") : "",
    counts.topics ? part(counts.topics, "topic") : ""].filter(Boolean).join(" · ");
}

/** What to say over a canvas with no items on it, or null when there is something to see. */
export function emptyMessage(state: { items: number; filtered: boolean; isolated: string | null }): string | null {
  if (state.items > 0) return null;
  if (state.filtered) return "Nothing matches these filters.";
  if (state.isolated) return `No items in ${state.isolated} yet.`;
  return "No items in your Collections yet.";
}

/** A request that never answers is reported as a failure instead of loading for ever. */
export function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("This took too long to load.")), ms);
    work.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}
