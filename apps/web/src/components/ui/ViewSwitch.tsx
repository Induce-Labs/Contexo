"use client";

import { useSyncExternalStore, type ReactNode } from "react";

import { FolderOutlineIcon, GridIcon, ListIcon } from "@/components/icons";
import { GlideGroup } from "@/components/ui/GlideGroup";

export type LibraryView = "folder" | "list";

const CHANGED = "contexo:library-view";

function subscribe(notify: () => void) {
  window.addEventListener(CHANGED, notify);
  return () => window.removeEventListener(CHANGED, notify);
}

/** Folder or list, remembered per page in this browser. The server renders the list. */
export function useLibraryView(key: string): [LibraryView, (view: LibraryView) => void] {
  const storageKey = `contexo.view.${key}`;
  const view = useSyncExternalStore<LibraryView>(
    subscribe,
    () => (window.localStorage.getItem(storageKey) === "folder" ? "folder" : "list"),
    () => "list",
  );
  return [view, (next) => {
    window.localStorage.setItem(storageKey, next);
    window.dispatchEvent(new Event(CHANGED));
  }];
}

/** The switch on its own, for a page whose list reads the same stored view. */
export function StoredViewSwitch({ storageKey }: { storageKey: string }) {
  const [view, setView] = useLibraryView(storageKey);
  return <ViewSwitch view={view} onChange={setView} />;
}

type Option<T extends string> = readonly [id: T, label: string, Icon: (props: { className?: string }) => ReactNode];

/** Two or more views side by side, one chosen. */
function Segmented<T extends string>({ label, view, options, onChange, className = "" }: {
  label: string; view: T; options: readonly Option<T>[]; onChange: (view: T) => void; className?: string;
}) {
  return (
    <GlideGroup label={label} selected={view} highlight="rounded-lg bg-accent-soft" className={`inline-flex gap-0.5 rounded-[11px] border border-border bg-surface p-[3px] ${className}`}>
      {options.map(([id, text, Icon]) => (
        <button
          key={id}
          type="button"
          aria-pressed={view === id}
          onClick={() => onChange(id)}
          className={`flex h-8 items-center gap-1.5 rounded-lg px-3 text-[13px] font-medium ${view === id ? "bg-accent-soft text-foreground" : "text-muted hover:text-foreground"}`}
        >
          <Icon className="h-4 w-4" />
          {text}
        </button>
      ))}
    </GlideGroup>
  );
}

export function ViewSwitch({ view, onChange }: { view: LibraryView; onChange: (view: LibraryView) => void }) {
  return <Segmented label="View" view={view} onChange={onChange} className="ml-auto" options={[["folder", "Folder", FolderOutlineIcon], ["list", "List", ListIcon]]} />;
}

export function GridListSwitch({ view, onChange, label = "View" }: { view: "grid" | "list"; onChange: (view: "grid" | "list") => void; label?: string }) {
  return <Segmented label={label} view={view} onChange={onChange} options={[["grid", "Grid", GridIcon], ["list", "List", ListIcon]]} />;
}
