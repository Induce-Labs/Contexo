import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { FolderContents } from "@/components/folder-contents";
import { ArrowLeftIcon } from "@/components/icons";
import { getCategoryById } from "@/lib/categories";

type FolderPageProps = {
  params: Promise<{ categoryId: string; folderId: string }>;
};

function FolderPageFallback() {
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

async function FolderPageContent({ params }: FolderPageProps) {
  const { categoryId, folderId } = await params;
  const category = getCategoryById(categoryId);
  if (!category) {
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
          <span className="font-medium text-foreground">Folder</span>
        </nav>
      </div>

      <FolderContents
        mode="folder"
        categoryId={categoryId}
        folderId={folderId}
        initialName="Folder"
      />
    </div>
  );
}

export default function FolderPage({ params }: FolderPageProps) {
  return (
    <Suspense fallback={<FolderPageFallback />}>
      <FolderPageContent params={params} />
    </Suspense>
  );
}
