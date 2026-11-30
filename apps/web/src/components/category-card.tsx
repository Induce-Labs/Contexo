import Link from "next/link";
import type { ComponentType, SVGProps } from "react";

import { ArrowUpRightIcon, ImageGlyph, LinksGlyph, PdfGlyph, TextGlyph } from "@/components/icons";
import {
  type CategoryDefinition,
  type CategoryTone,
  toneBackgroundClass,
} from "@/lib/categories";

const TONE_ICONS: Record<CategoryTone, ComponentType<SVGProps<SVGSVGElement>>> = {
  links: LinksGlyph,
  images: ImageGlyph,
  texts: TextGlyph,
  pdfs: PdfGlyph,
};

export function CategoryCard({ category }: { category: CategoryDefinition }) {
  const Icon = TONE_ICONS[category.tone];

  return (
    <Link
      href={`/categories/${category.id}`}
      className={`group relative block min-h-[220px] overflow-hidden rounded-[24px] p-5 pb-16 shadow-[0_8px_30px_rgba(0,0,0,0.04)] transition-transform duration-200 hover:-translate-y-0.5 ${toneBackgroundClass(category.tone)}`}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-foreground/10 text-foreground shadow-sm">
          <Icon className="h-3.5 w-3.5" />
        </span>
        <span className="rounded-full bg-foreground/10 px-2.5 py-0.5 text-[11px] font-medium text-foreground">
          {category.itemCount} items
        </span>
      </div>

      <h2 className="mt-5 text-[22px] font-semibold leading-none tracking-tight text-foreground">
        {category.name}
      </h2>
      <p className="mt-2 max-w-[16rem] text-xs text-muted-strong">{category.description}</p>

      <ul className="mt-4 space-y-2">
        {category.previewLabels.map((label) => (
          <li key={label} className="flex items-start gap-2 text-xs text-foreground/85">
            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-foreground/55" />
            <span className="line-clamp-1">{label}</span>
          </li>
        ))}
      </ul>

      <div className="notch-corner" aria-hidden />
      <span className="absolute bottom-3 right-3 z-10 flex h-12 w-12 items-center justify-center rounded-full bg-accent text-[#111111] transition-transform group-hover:scale-105">
        <ArrowUpRightIcon className="h-4 w-4" />
      </span>
    </Link>
  );
}
