/**
 * Web category catalog + re-exports of shared taxonomy from @contexo/contracts.
 */

import {
  LINK_SOURCE_FOLDERS as CONTRACT_LINK_SOURCE_FOLDERS,
  isLinkSourceSection,
  type CategoryId,
} from "@contexo/contracts";

export type { CategoryId, ContentType, LinkSourceSection } from "@contexo/contracts";
export {
  CATEGORY_IDS,
  CONTENT_TYPES,
  CATEGORY_BY_CONTENT_TYPE,
  LINK_SOURCE_SECTIONS,
  LINK_SOURCE_SECTION_LABELS,
  isCategoryId,
  isContentType,
  isLinkSourceSection,
} from "@contexo/contracts";

/** Alias used by category cards / glass folder tone props. */
export type CategoryTone = CategoryId;

export type CategoryDefinition = {
  id: CategoryId;
  name: string;
  description: string;
  /** Short labels shown on the folder's peeking papers. */
  previewLabels: string[];
  tone: CategoryTone;
};

export const CATEGORIES: CategoryDefinition[] = [
  {
    id: "links",
    name: "Links",
    description: "Web pages and articles, plus YouTube, LinkedIn, X and Instagram links.",
    previewLabels: ["Articles", "YouTube", "LinkedIn"],
    tone: "links",
  },
  {
    id: "images",
    name: "Images/Screenshots",
    description: "Images from any webpage, photos, UI screenshots and Instagram photo posts.",
    previewLabels: ["Screenshots", "Photos", "Posts"],
    tone: "images",
  },
  {
    id: "texts",
    name: "Texts",
    description: "Highlighted selections, quotes, short notes and post text from the extension.",
    previewLabels: ["Quotes", "Notes", "Highlights"],
    tone: "texts",
  },
  {
    id: "pdfs",
    name: "Other formats",
    description: "PDFs, Word docs, spreadsheets, slides and other files.",
    previewLabels: ["PDF", "Docs", "Slides"],
    tone: "pdfs",
  },
];

/** System-generated source folders inside Links (not user-created). */
export const LINK_SOURCE_FOLDERS = CONTRACT_LINK_SOURCE_FOLDERS;

export const LINK_SOURCE_FOLDER_IDS = new Set(
  LINK_SOURCE_FOLDERS.map((folder) => folder.id),
);

export const DEMO_LINK_ITEMS = [
  {
    id: "demo-linkedin-1",
    title: "How Teams Organize Cross-App Knowledge in 2026",
    sourceSection: "linkedin",
    meta: "linkedin.com • Post by Elena Vance",
    url: "https://linkedin.com",
  },
] as const;

export function isLinkSourceFolderId(id: string): boolean {
  return isLinkSourceSection(id);
}

export function getCategoryById(id: string): CategoryDefinition | undefined {
  return CATEGORIES.find((category) => category.id === id);
}

export function toneBackgroundClass(tone: CategoryTone): string {
  switch (tone) {
    case "links":
      return "bg-card-links";
    case "images":
      return "bg-card-images";
    case "texts":
      return "bg-card-texts";
    case "pdfs":
      return "bg-card-pdfs";
  }
}
