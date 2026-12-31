"use client";

import { useState } from "react";

import { GridListSwitch } from "@/components/ui/ViewSwitch";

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

  return <GridListSwitch label="Category view" view={view} onChange={selectView} />;
}
