/**
 * Provisional Phase 1 category list from the PRD discussion.
 * Preview copy mirrors the approved dashboard mock for the Categories landing.
 */

export type CategoryTone = "links" | "images" | "texts" | "pdfs";

export type CategoryDefinition = {
  id: string;
  name: string;
  description: string;
  /** Placeholder until live counts come from the API. */
  itemCount: number;
  previewLabels: string[];
  tone: CategoryTone;
};

export const CATEGORIES: CategoryDefinition[] = [
  {
    id: "links",
    name: "Links",
    description: "Saved articles, videos, posts & bookmarks",
    itemCount: 6,
    previewLabels: [
      "Building Context-Aware AI Workspaces",
      "How Teams Organize Cross-App Knowledge in 2026",
      "Thread: Minimalist Content Retrieval Pipelines",
    ],
    tone: "links",
  },
  {
    id: "images",
    name: "Images/Screenshots",
    description: "UI captures, diagrams & visual references",
    itemCount: 4,
    previewLabels: [
      "Notched Card Layout — Reference Shot",
      "Obsidian Palette Contrast Sheet",
      "Contexo Connector Sync Flow Diagram",
    ],
    tone: "images",
  },
  {
    id: "texts",
    name: "Texts",
    description: "Highlights, snippets, quotes & notes",
    itemCount: 0,
    previewLabels: [],
    tone: "texts",
  },
  {
    id: "pdfs",
    name: "PDFs",
    description: "Research papers, decks & manuals",
    itemCount: 3,
    previewLabels: [
      "Retrieval-Augmented Generation Survey 2025.pdf",
      "Hybrid Semantic + Lexical Indexing Benchmarks.pdf",
      "Contexo Phase 1 Architecture Brief.pdf",
    ],
    tone: "pdfs",
  },
];

/** System-generated source folders inside Links (not user-created). */
export const LINK_SOURCE_FOLDERS = [
  { id: "linkedin", name: "LinkedIn" },
  { id: "youtube", name: "YouTube" },
  { id: "x", name: "X" },
  { id: "instagram", name: "Instagram" },
  { id: "websites", name: "Websites" },
  { id: "others", name: "Others" },
] as const;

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
  return LINK_SOURCE_FOLDER_IDS.has(id as (typeof LINK_SOURCE_FOLDERS)[number]["id"]);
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
