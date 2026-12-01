"use client";

import {
  CategoryWorkspaceShell,
  type CategoryWorkspaceConfig,
  type DisplayFolder,
} from "@/components/categories/CategoryWorkspaceShell";
import { DEMO_LINK_ITEMS, LINK_SOURCE_FOLDERS } from "@/lib/categories";

export function LinksWorkspace({ categoryName }: { categoryName: string }) {
  const config: CategoryWorkspaceConfig = {
    categoryId: "links",
    categoryName,
    tone: "links",
    description: "System source folders, General, and any folders you create.",
    emptyMessage: "General is ready. Create another folder anytime.",
    allowsUploads: true,
    includeLinkSources: true,
    buildDisplayFolders: ({ rootFolders, sections }) => {
      const sectionCountMap = new Map(sections.map((section) => [section.id, section.item_count]));
      const sourceFolders: DisplayFolder[] = LINK_SOURCE_FOLDERS.map((folder) => {
        const liveCount = sectionCountMap.get(folder.id);
        const demoCount =
          liveCount === undefined
            ? DEMO_LINK_ITEMS.filter((item) => item.sourceSection === folder.id).length
            : liveCount;
        return {
          id: folder.id,
          name: folder.name,
          itemCount: liveCount ?? demoCount,
          kind: "source",
        };
      });
      const userFolders: DisplayFolder[] = rootFolders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        itemCount: folder.item_count ?? 0,
        kind: "user",
      }));
      return [...sourceFolders, ...userFolders];
    },
  };

  return <CategoryWorkspaceShell config={config} />;
}
