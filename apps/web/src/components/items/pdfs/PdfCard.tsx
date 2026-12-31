import type { ItemResponse } from "@/lib/api";

import { StackCard } from "../StackCard";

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

/** PDFs and other files: the coloured file-type icon, title, type, size and date. */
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
    <StackCard
      tone="pdfs"
      onOpen={() => onOpen(item)}
      title={item.title || item.source_domain || "Untitled file"}
      detail={[kind.name, size, date].filter(Boolean).join(" · ")}
      preview={
        <span className="grid h-full place-items-center" aria-hidden>
          <span className="cx-file" style={{ "--k": kind.color } as React.CSSProperties}>
            <span className="cx-file-page">
              <Glyph kind={kind.glyph} />
              <b>{kind.label}</b>
            </span>
          </span>
        </span>
      }
    />
  );
}
