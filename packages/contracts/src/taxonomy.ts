/**
 * Single source of truth for Phase 1 category / content-type taxonomy.
 * Keep FastAPI `app/services/taxonomy.py` aligned with this file.
 */

export const CATEGORY_IDS = ["links", "images", "texts", "pdfs"] as const;
export type CategoryId = (typeof CATEGORY_IDS)[number];

export const CONTENT_TYPES = ["link", "image", "text", "pdf"] as const;
export type ContentType = (typeof CONTENT_TYPES)[number];

export const CATEGORY_BY_CONTENT_TYPE: Record<ContentType, CategoryId> = {
  link: "links",
  image: "images",
  text: "texts",
  pdf: "pdfs",
};

/** Ordered Links system source sections (virtual folders, not DB folders). */
export const LINK_SOURCE_SECTIONS = [
  "linkedin",
  "youtube",
  "x",
  "instagram",
  "websites",
  "others",
] as const;

export type LinkSourceSection = (typeof LINK_SOURCE_SECTIONS)[number];

export const LINK_SOURCE_SECTION_LABELS: Record<LinkSourceSection, string> = {
  linkedin: "LinkedIn",
  youtube: "YouTube",
  x: "X",
  instagram: "Instagram",
  websites: "Websites",
  others: "Others",
};

export const LINK_SOURCE_FOLDERS = LINK_SOURCE_SECTIONS.map((id) => ({
  id,
  name: LINK_SOURCE_SECTION_LABELS[id],
}));

export function isCategoryId(value: string): value is CategoryId {
  return (CATEGORY_IDS as readonly string[]).includes(value);
}

export function isContentType(value: string): value is ContentType {
  return (CONTENT_TYPES as readonly string[]).includes(value);
}

export function isLinkSourceSection(value: string): value is LinkSourceSection {
  return (LINK_SOURCE_SECTIONS as readonly string[]).includes(value);
}
