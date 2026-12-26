import type { UnifiedNode } from "@/lib/api";

export type Point = { x: number; y: number };
export type Region = Point & { id: string; radius: number };

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const STEP = 46;
// Places left empty at the start of a spiral, so the Space in the middle and its lines have room.
const HUB_GAP = 4;

// A stable small number from an id, so a node keeps its offset between loads.
function hash(id: string) {
  let value = 2166136261;
  for (let i = 0; i < id.length; i++) value = Math.imul(value ^ id.charCodeAt(i), 16777619);
  return (value >>> 0) / 4294967296;
}

const offset = (id: string, distance: number): Point => {
  const angle = hash(id) * Math.PI * 2;
  return { x: Math.cos(angle) * distance, y: Math.sin(angle) * distance };
};

const centre = (points: Point[]): Point => ({
  x: points.reduce((sum, p) => sum + p.x, 0) / points.length,
  y: points.reduce((sum, p) => sum + p.y, 0) / points.length,
});

// Newest in the middle, so loading older items adds to the outside and moves nothing already placed.
const newestFirst = (a: UnifiedNode, b: UnifiedNode) =>
  (b.added_at ?? "").localeCompare(a.added_at ?? "") || a.id.localeCompare(b.id);

/**
 * Deterministic positions: each Space is a hub on a ring, its items spiral around it from the newest, and anything belonging to several Spaces sits between them.
 */
export function layoutBrain(nodes: UnifiedNode[], links: { source: string; target: string }[]) {
  const spaces = nodes.filter(n => n.type === "space");
  const items = nodes.filter(n => n.type === "item").sort(newestFirst);
  const positions = new Map<string, Point>();

  const own = new Map<string, UnifiedNode[]>(spaces.map(s => [s.space_id!, []]));
  for (const item of items) if (item.space_ids?.length === 1) own.get(item.space_ids[0])?.push(item);

  // Room for the items loaded, in steps of 5: sizing for everything a Space holds leaves a few dots lost around it.
  const radius = (s: UnifiedNode) => STEP * Math.sqrt(Math.ceil(Math.max(own.get(s.space_id!)!.length, 1) / 5) * 5 + HUB_GAP) + 40;
  const around = spaces.reduce((sum, s) => sum + 2 * radius(s) + 160, 0);
  const ring = spaces.length > 1 ? Math.max(around / (2 * Math.PI), Math.max(...spaces.map(radius)) + 120) : 0;

  let turned = 0;
  const regions: Region[] = spaces.map(space => {
    const share = (2 * radius(space) + 160) / around;
    const angle = (turned + share / 2) * Math.PI * 2 - Math.PI / 2;
    turned += share;
    const region = { id: space.space_id!, radius: radius(space), x: Math.cos(angle) * ring, y: Math.sin(angle) * ring };
    positions.set(space.id, region);
    return region;
  });
  const anchor = new Map(regions.map(r => [r.id, r]));

  const spiral = (middle: Point, index: number, gap = 0.6): Point => {
    const distance = STEP * Math.sqrt(index + gap);
    return { x: middle.x + Math.cos(index * GOLDEN) * distance, y: middle.y + Math.sin(index * GOLDEN) * distance };
  };
  for (const [spaceId, members] of own) members.forEach((item, i) => positions.set(item.id, spiral(anchor.get(spaceId)!, i, HUB_GAP)));

  for (const item of items) {
    if ((item.space_ids?.length ?? 0) < 2) continue;
    const middle = centre(item.space_ids!.flatMap(id => anchor.get(id) ?? []));
    const nudge = offset(item.id, STEP * 1.5);
    positions.set(item.id, { x: middle.x + nudge.x, y: middle.y + nudge.y });
  }

  // Items in no Space form their own patch to the right of the ring.
  const unfiled = items.filter(n => n.unfiled);
  const patch = { x: ring + Math.max(0, ...regions.map(r => r.radius)) + STEP * Math.sqrt(unfiled.length + 6) + 160, y: 0 };
  unfiled.forEach((item, i) => positions.set(item.id, spiral(patch, i)));

  const linked = new Map<string, string[]>();
  for (const { source, target } of links) linked.set(target, [...(linked.get(target) ?? []), source]);
  for (const node of nodes) {
    if (positions.has(node.id)) continue;
    const near = (linked.get(node.id) ?? []).flatMap(id => positions.get(id) ?? []);
    const middle = near.length ? centre(near) : { x: 0, y: 0 };
    const nudge = offset(node.id, STEP * (near.length > 1 ? 0.6 : 0.9));
    positions.set(node.id, { x: middle.x + nudge.x, y: middle.y + nudge.y });
  }

  return { positions, regions, unfiled: unfiled.length ? { ...patch, radius: STEP * Math.sqrt(unfiled.length + 6) + 60 } : null };
}
