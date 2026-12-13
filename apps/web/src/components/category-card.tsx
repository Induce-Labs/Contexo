import Link from "next/link";

import { FolderCard, type FolderTone } from "@/components/categories/FolderCard";
import type { CategoryDefinition } from "@/lib/categories";

type CardCategory = CategoryDefinition | (Omit<CategoryDefinition, "id" | "tone"> & { id: "imported-folders"; tone: FolderTone });

/** Collection tile: each format is a folder whose papers preview what it holds, with its description on the front. */
export function CategoryCard({ category }: { category: CardCategory }) {
  return (
    <Link
      href={`/categories/${category.id}`}
      className="block rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"
    >
      <FolderCard
        tone={category.tone}
        name={category.name}
        peek={category.previewLabels.slice(0, 3)}
        note={category.description}
      />
    </Link>
  );
}
