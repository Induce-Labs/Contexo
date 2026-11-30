import type { CategoryTone } from "@/lib/categories";

/** Shared folder tile glyph; tone only affects color token, no category logic. */
export function FolderGlyph({ tone }: { tone: CategoryTone }) {
  return (
    <div className="relative mb-4 h-16 w-[4.75rem]" data-folder-tone={tone}>
      <div className="absolute left-0 top-2 h-12 w-[4.75rem] rounded-md bg-folder shadow-sm" />
      <div className="absolute left-0 top-0 h-4 w-10 rounded-t-md bg-[#cbb28f] opacity-90" />
      <span className="absolute inset-x-0 top-7 text-center text-[9px] font-semibold tracking-[0.18em] text-muted-strong opacity-80">
        CONTEXO
      </span>
    </div>
  );
}
