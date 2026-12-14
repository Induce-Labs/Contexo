import type { ItemResponse } from "@/lib/api";

type FileKind = { label: string; name: string; color: string; glyph: "lines" | "grid" | "slides" | "word" | "zip" | "code" };

const KINDS: Record<string, FileKind> = {
  pdf: { label: "PDF", name: "PDF document", color: "#e5484d", glyph: "lines" },
  doc: { label: "DOC", name: "Word document", color: "#2b6be6", glyph: "word" },
  docx: { label: "DOCX", name: "Word document", color: "#2b6be6", glyph: "word" },
  xls: { label: "XLS", name: "Spreadsheet", color: "#1f9d55", glyph: "grid" },
  xlsx: { label: "XLSX", name: "Spreadsheet", color: "#1f9d55", glyph: "grid" },
  csv: { label: "CSV", name: "Spreadsheet", color: "#1f9d55", glyph: "grid" },
  ppt: { label: "PPT", name: "Presentation", color: "#f97316", glyph: "slides" },
  pptx: { label: "PPTX", name: "Presentation", color: "#f97316", glyph: "slides" },
  txt: { label: "TXT", name: "Text file", color: "#7c6fd6", glyph: "lines" },
  md: { label: "MD", name: "Markdown file", color: "#7c6fd6", glyph: "lines" },
  zip: { label: "ZIP", name: "Archive", color: "#8b5cf6", glyph: "zip" },
  rar: { label: "RAR", name: "Archive", color: "#8b5cf6", glyph: "zip" },
  html: { label: "HTML", name: "Web page", color: "#ea580c", glyph: "code" },
  json: { label: "JSON", name: "Data file", color: "#0d9488", glyph: "code" },
  sql: { label: "SQL", name: "Database file", color: "#2563eb", glyph: "code" },
};

const MIME_EXT: Record<string, string> = {
  "application/pdf": "pdf",
  "application/msword": "doc",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
  "application/vnd.ms-excel": "xls",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
  "text/csv": "csv",
  "application/vnd.ms-powerpoint": "ppt",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
  "text/plain": "txt",
  "text/markdown": "md",
  "application/zip": "zip",
  "text/html": "html",
  "application/json": "json",
};

export function fileKind(item: ItemResponse): FileKind {
  const fromName = (item.title || item.source_url || "").toLowerCase().match(/\.([a-z0-9]{2,5})(?:$|[?#])/)?.[1];
  const ext = (fromName && KINDS[fromName] ? fromName : null) || (item.mime_type ? MIME_EXT[item.mime_type] : null) || (item.content_type === "pdf" ? "pdf" : "");
  const upper = (fromName || "file").toUpperCase().slice(0, 4);
  return KINDS[ext] ?? { label: upper, name: "File", color: "#8b7fd1", glyph: "lines" };
}

function formatSize(bytes: number | null | undefined): string {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const SAVED_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

export function Glyph({ kind }: { kind: FileKind["glyph"] }) {
  const common = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2.4, strokeLinecap: "round" as const, "aria-hidden": true };
  if (kind === "grid") return <svg {...common}><rect x="4" y="4" width="7" height="7" rx="1.5" fill="currentColor" stroke="none" /><rect x="13" y="4" width="7" height="7" rx="1.5" fill="currentColor" stroke="none" /><rect x="4" y="13" width="7" height="7" rx="1.5" fill="currentColor" stroke="none" /><rect x="13" y="13" width="7" height="7" rx="1.5" fill="currentColor" stroke="none" /></svg>;
  if (kind === "slides") return <svg {...common}><rect x="4" y="5" width="16" height="11" rx="2" /><path d="M12 16v3M8 19h8" /></svg>;
  if (kind === "word") return <svg {...common}><path d="m5 6 2.5 12L12 8l4.5 10L19 6" /></svg>;
  if (kind === "zip") return <svg {...common}><rect x="5" y="4" width="14" height="16" rx="3" /><path d="M12 4v3M12 9v2M12 13v2" /></svg>;
  if (kind === "code") return <svg {...common}><path d="m9 7-5 5 5 5M15 7l5 5-5 5" /></svg>;
  return <svg {...common}><path d="M5 7h14M5 12h9M5 17h11" /></svg>;
}

/** PDFs and other files: a coloured file-type icon (like the link card's logo), title, type and size, Open pill + date. */
export function PdfCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const kind = fileKind(item);
  const size = formatSize(item.byte_size);
  const saved = new Date(item.created_at);
  const date = Number.isNaN(saved.getTime()) ? "" : SAVED_DATE.format(saved);
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="group grid h-full w-full grid-cols-[auto_minmax(0,1fr)] items-center gap-4 rounded-[22px] border border-border bg-surface px-4 py-4 text-left shadow-[0_22px_40px_-30px_var(--card-shadow)] transition-transform duration-300 hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background motion-reduce:transition-none motion-reduce:hover:translate-y-0"
      >
        <span className="cx-file ml-1" style={{ "--k": kind.color } as React.CSSProperties} aria-hidden>
          <span className="cx-file-page">
            <Glyph kind={kind.glyph} />
            <b>{kind.label}</b>
          </span>
        </span>
        <span className="grid min-w-0 gap-1">
          <span className="line-clamp-2 break-words font-display text-[15px] font-bold leading-tight text-foreground">{item.title || item.source_domain || "Untitled file"}</span>
          <span className="truncate text-[11px] text-muted">{kind.name}{size ? ` · ${size}` : ""}</span>
          <span className="mt-1 flex items-center gap-2 pr-9">
            <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-ink px-2.5 py-1 text-[11px] font-bold text-on-ink shadow-[0_6px_14px_-6px_var(--card-shadow)]">
              Open
              <svg viewBox="0 0 24 24" className="h-2.5 w-2.5" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden><path d="M7 17 17 7M9 7h8v8" /></svg>
            </span>
            {date ? <span className="truncate text-[11px] font-semibold text-muted">{date}</span> : null}
          </span>
        </span>
      </button>
    </li>
  );
}
