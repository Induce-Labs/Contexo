import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { CategoryViewToggle } from "@/components/category-view-toggle";
import { CategoryWorkspace } from "@/components/category-workspace";
import { ArrowLeftIcon } from "@/components/icons";
import { CATEGORIES, getCategoryById } from "@/lib/categories";

type CategoryDetailPageProps = {
  params: Promise<{ categoryId: string }>;
};

export function generateStaticParams() {
  return CATEGORIES.map((category) => ({ categoryId: category.id }));
}

function CategoryDetailFallback() {
  return (
    <div className="w-full">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <Link
            href="/categories"
            className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3.5 py-2 text-sm font-medium text-foreground"
          >
            <ArrowLeftIcon className="h-3.5 w-3.5" />
            Back
          </Link>
          <nav className="flex items-center gap-2 text-sm text-muted" aria-label="Breadcrumb">
            <Link href="/categories" className="hover:text-foreground">
              Collection
            </Link>
            <span aria-hidden>{">"}</span>
            <span className="h-4 w-16 animate-pulse rounded bg-accent-soft" />
          </nav>
        </div>
        <div className="h-10 w-28 rounded-full bg-accent-soft" />
      </div>
      <div className="h-64 animate-pulse rounded-[24px] border border-border bg-surface" />
    </div>
  );
}

async function CategoryDetailContent({
  params,
}: {
  params: Promise<{ categoryId: string }>;
}) {
  const { categoryId } = await params;
  const category = getCategoryById(categoryId);

  if (!category) {
    notFound();
  }

  return (
    <div className="w-full">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <Link
            href="/categories"
            className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3.5 py-2 text-sm font-medium text-foreground"
          >
            <ArrowLeftIcon className="h-3.5 w-3.5" />
            Back
          </Link>
          <nav className="flex items-center gap-2 text-sm text-muted" aria-label="Breadcrumb">
            <Link href="/categories" className="hover:text-foreground">
              Collection
            </Link>
            <span aria-hidden>{">"}</span>
            <span className="font-medium text-foreground">{category.name}</span>
          </nav>
        </div>
        {category.id !== "pdfs" ? (
          <Suspense fallback={<div className="h-10 w-28 rounded-full bg-accent-soft" />}>
            <CategoryViewToggle />
          </Suspense>
        ) : null}
      </div>

      <CategoryWorkspace categoryId={category.id} categoryName={category.name} />
    </div>
  );
}

export default function CategoryDetailPage({ params }: CategoryDetailPageProps) {
  return (
    <Suspense fallback={<CategoryDetailFallback />}>
      <CategoryDetailContent params={params} />
    </Suspense>
  );
}
