"use client";

import { useState } from "react";

const STORAGE_KEY = "contexo.categoryView";
export const CATEGORY_VIEW_EVENT = "contexo:category-view";

export type ViewMode = "grid" | "list";

export function readStoredView(): ViewMode {
  if (typeof window === "undefined") {
    return "grid";
  }
  const value = window.localStorage.getItem(STORAGE_KEY);
  return value === "list" ? "list" : "grid";
}

export function CategoryViewToggle() {
  const [view, setView] = useState<ViewMode>(() => readStoredView());

  function selectView(next: ViewMode) {
    setView(next);
    window.localStorage.setItem(STORAGE_KEY, next);
    window.dispatchEvent(new CustomEvent(CATEGORY_VIEW_EVENT, { detail: next }));
  }

  return (
    <div
      className="inline-flex rounded-full bg-accent-soft p-1"
      role="group"
      aria-label="Category view"
    >
      {(["grid", "list"] as const).map((mode) => (
        <button
          key={mode}
          type="button"
          onClick={() => selectView(mode)}
          className={`rounded-full px-4 py-2 text-xs font-semibold capitalize transition-colors ${
            view === mode ? "bg-[#E6E0FB] text-foreground" : "text-muted-strong hover:text-foreground"
          }`}
          aria-pressed={view === mode}
        >
          {mode}
        </button>
      ))}
    </div>
  );
}
