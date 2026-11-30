"use client";

import {
  CategoryWorkspaceShell,
  type CategoryWorkspaceConfig,
} from "@/components/categories/CategoryWorkspaceShell";

export function PdfsWorkspace({ categoryName }: { categoryName: string }) {
  const config: CategoryWorkspaceConfig = {
    categoryId: "pdfs",
    categoryName,
    tone: "pdfs",
    description: `Folders in ${categoryName}.`,
    emptyMessage: "No folders yet.",
    allowsUploads: true,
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
