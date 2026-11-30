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
    description: "Saved selections appear in General after you add your first text.",
    emptyMessage:
      "No texts yet. Save a selection from the extension to create the General folder.",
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
