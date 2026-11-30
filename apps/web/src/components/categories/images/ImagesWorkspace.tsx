"use client";

import {
  CategoryWorkspaceShell,
  type CategoryWorkspaceConfig,
} from "@/components/categories/CategoryWorkspaceShell";

export function ImagesWorkspace({ categoryName }: { categoryName: string }) {
  const config: CategoryWorkspaceConfig = {
    categoryId: "images",
    categoryName,
    tone: "images",
    description: `Folders in ${categoryName}.`,
    emptyMessage:
      "No images yet. Right-click an image in the browser and choose Add image to Contexo to create the General folder.",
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
