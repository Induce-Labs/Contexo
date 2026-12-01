"use client";

import {
  CategoryWorkspaceShell,
  type CategoryWorkspaceConfig,
} from "@/components/categories/CategoryWorkspaceShell";

export function TextsWorkspace({ categoryName }: { categoryName: string }) {
  const config: CategoryWorkspaceConfig = {
    categoryId: "texts",
    categoryName,
    tone: "texts",
    description: "Saved selections land in the General folder. Create more folders as you like.",
    emptyMessage: "No texts yet. Save a selection from the extension to fill General.",
    allowsUploads: false,
    includeLinkSources: false,
    buildDisplayFolders: ({ rootFolders }) =>
      rootFolders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        itemCount: folder.item_count ?? 0,
        kind: "user" as const,
      })),
  };

  return <CategoryWorkspaceShell config={config} />;
}
