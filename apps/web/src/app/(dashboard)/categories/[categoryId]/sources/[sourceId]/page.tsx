import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { FolderContents } from "@/components/folder-contents";
import { ArrowLeftIcon } from "@/components/icons";
import {
  getCategoryById,
  isLinkSourceFolderId,
  LINK_SOURCE_FOLDERS,
} from "@/lib/categories";

type SourcePageProps = {
  params: Promise<{ categoryId: string; sourceId: string }>;
};

function SourcePageFallback() {
  return (
    <div className="mx-auto w-full max-w-5xl">
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div className="h-10 w-20 animate-pulse rounded-full bg-accent-soft" />
        <div className="h-4 w-48 animate-pulse rounded bg-accent-soft" />
      </div>
      <div className="h-64 animate-pulse rounded-[24px] border border-border bg-surface" />
    </div>
  );
}

async function SourceFolderContent({ params }: SourcePageProps) {
  const { categoryId, sourceId } = await params;
  const category = getCategoryById(categoryId);
  if (!category || categoryId !== "links" || !isLinkSourceFolderId(sourceId)) {
    notFound();
  }

  const source = LINK_SOURCE_FOLDERS.find((folder) => folder.id === sourceId);
  if (!source) {
    notFound();
  }

  return (
    <div className="mx-auto w-full max-w-5xl">
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <Link
          href={`/categories/${categoryId}`}
          className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3.5 py-2 text-sm font-medium text-foreground"
        >
          <ArrowLeftIcon className="h-3.5 w-3.5" />
          Back
        </Link>
        <nav className="flex flex-wrap items-center gap-2 text-sm text-muted" aria-label="Breadcrumb">
          <Link href="/categories" className="hover:text-foreground">
            Categories
          </Link>
          <span aria-hidden>{">"}</span>
          <Link href={`/categories/${categoryId}`} className="hover:text-foreground">
            {category.name}
          </Link>
          <span aria-hidden>{">"}</span>
          <span className="font-medium text-foreground">{source.name}</span>
        </nav>
      </div>

      <FolderContents
        mode="source"
        categoryId={categoryId}
        sourceId={sourceId}
        initialName={source.name}
      />
    </div>
  );
}

export default function SourceFolderPage({ params }: SourcePageProps) {
  return (
    <Suspense fallback={<SourcePageFallback />}>
      <SourceFolderContent params={params} />
    </Suspense>
  );
}
