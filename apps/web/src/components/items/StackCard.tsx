import type { CSSProperties, ReactNode } from "react";

export type StackTone = "links" | "images" | "texts" | "pdfs" | "notion";

/** The sheets behind each format: deep, main and light, in the same family as its folder. */
const COLOURS: Record<StackTone, [string, string, string]> = {
  links: ["#7a1f2b", "#ff8a4c", "#ffd166"],
  images: ["#141f52", "#3f8cff", "#8fe3ff"],
  texts: ["#3b3a46", "#8b8998", "#d6d6de"],
  pdfs: ["#22124d", "#9a6bff", "#ff9ec0"],
  notion: ["#4a2a0b", "#ffc233", "#ff8a4c"],
};

/** The look shared by every item card: two fanned colour sheets behind a front with a preview, title and detail line. */
export function stackStyle(tone: StackTone): CSSProperties {
  const [deep, main, light] = COLOURS[tone];
  return { "--a": deep, "--b": main, "--c": light } as CSSProperties;
}

export const STACK_FRONT = "cx-stack-front flex w-full flex-col rounded-[14px] border border-border bg-surface p-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background";

export function StackContent({ preview, title, detail }: { preview: ReactNode; title: string; detail: ReactNode }) {
  return (
    <>
      <span className="relative block h-28 w-full overflow-hidden rounded-lg bg-accent-soft">{preview}</span>
      <span className="grid min-w-0 gap-0.5 px-1.5 pb-1 pr-9 pt-2">
        <span className="truncate text-[14px] font-semibold tracking-[-0.01em] text-foreground">{title}</span>
        <span className="truncate text-[11px] text-muted">{detail}</span>
      </span>
    </>
  );
}

export function StackSheets() {
  return (
    <>
      <span className="cx-stack-sheet cx-stack-sheet-1" aria-hidden />
      <span className="cx-stack-sheet cx-stack-sheet-2" aria-hidden />
    </>
  );
}

export function StackCard({ tone, onOpen, ...content }: { tone: StackTone; onOpen: () => void; preview: ReactNode; title: string; detail: ReactNode }) {
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <div className="cx-stack" style={stackStyle(tone)}>
        <StackSheets />
        <button type="button" onClick={onOpen} className={STACK_FRONT}>
          <StackContent {...content} />
        </button>
      </div>
    </li>
  );
}
