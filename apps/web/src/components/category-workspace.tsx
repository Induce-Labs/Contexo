"use client";

import { ImagesWorkspace } from "@/components/categories/images/ImagesWorkspace";
import { LinksWorkspace } from "@/components/categories/links/LinksWorkspace";
import { PdfsWorkspace } from "@/components/categories/pdfs/PdfsWorkspace";
import { TextsWorkspace } from "@/components/categories/texts/TextsWorkspace";
import { isCategoryId } from "@/lib/categories";

type CategoryWorkspaceProps = {
  categoryId: string;
  categoryName: string;
};

/** Thin switch — category-specific behavior lives under components/categories/*. */
export function CategoryWorkspace({ categoryId, categoryName }: CategoryWorkspaceProps) {
  if (!isCategoryId(categoryId)) {
    return <p className="text-sm text-muted">Unknown category.</p>;
  }

  switch (categoryId) {
    case "links":
      return <LinksWorkspace categoryName={categoryName} />;
    case "images":
      return <ImagesWorkspace categoryName={categoryName} />;
    case "texts":
      return <TextsWorkspace categoryName={categoryName} />;
    case "pdfs":
      return <PdfsWorkspace categoryName={categoryName} />;
  }
}
