"use client";

import { useEffect, useId, useRef, useState, type FormEvent, type MouseEvent as ReactMouseEvent } from "react";

export function ItemActionsMenu({
  itemId,
  currentName,
  disabled,
  showRename = true,
  showDownload,
  downloading,
  onRename,
  onRemove,
  onDownload,
  onRemoveFromSpace,
  onAddToSpace,
}: {
  itemId: string;
  currentName: string;
  disabled?: boolean;
  showRename?: boolean;
  showDownload?: boolean;
  downloading?: boolean;
  onRename?: (nextName: string) => Promise<void>;
  onRemove: () => void;
  onDownload?: () => void;
  onRemoveFromSpace?: () => void;
  onAddToSpace?: () => void;
}) {
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [value, setValue] = useState(currentName);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    function onPointerDown(event: globalThis.MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
        setRenaming(false);
        setError(null);
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        setRenaming(false);
        setError(null);
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  function openMenu(event: ReactMouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (disabled) {
      return;
    }
    setValue(currentName);
    setError(null);
    setRenaming(false);
    setOpen((current) => !current);
  }

  function startRename(event: ReactMouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    setValue(currentName);
    setError(null);
    setRenaming(true);
  }

  async function saveRename(event?: FormEvent | ReactMouseEvent) {
    event?.preventDefault();
    event?.stopPropagation();
    const next = value.trim().replace(/\s+/g, " ");
    if (!next) {
      setError("Name cannot be empty.");
      return;
    }
    if (next.length > 500) {
      setError("Name must be 500 characters or fewer.");
      return;
    }
    if (next === currentName.trim()) {
      setOpen(false);
      setRenaming(false);
      return;
    }
    if (!onRename) {
      setError("Rename is not available.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onRename(next);
      setOpen(false);
      setRenaming(false);
    } catch (renameError) {
      setError(renameError instanceof Error ? renameError.message : "Could not rename this item.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      ref={rootRef}
      className="absolute top-2 right-2 z-30"
      onClick={(event) => {
        event.stopPropagation();
      }}
    >
      <button
        type="button"
        aria-label="Item actions"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        disabled={disabled}
        onClick={openMenu}
        className="flex h-8 w-8 items-center justify-center rounded-full border border-border bg-surface/95 text-foreground shadow-sm hover:border-foreground/30 disabled:opacity-60"
      >
        <span className="flex items-center gap-0.5" aria-hidden={true}>
          <span className="h-1 w-1 rounded-full bg-current" />
          <span className="h-1 w-1 rounded-full bg-current" />
          <span className="h-1 w-1 rounded-full bg-current" />
        </span>
      </button>

      {open ? (
        <div
          id={menuId}
          role="menu"
          className="absolute top-10 right-0 w-52 overflow-hidden rounded-xl border border-border bg-surface shadow-[0_12px_30px_rgba(0,0,0,0.18)]"
        >
          {renaming ? (
            <form className="flex flex-col gap-2 p-3" onSubmit={(event) => void saveRename(event)}>
              <label className="sr-only" htmlFor={`rename-${itemId}`}>
                Name
              </label>
              <input
                id={`rename-${itemId}`}
                value={value}
                disabled={saving}
                maxLength={500}
                autoFocus
                onChange={(event) => setValue(event.target.value)}
                className="h-8 w-full rounded-lg border border-border bg-surface px-2 text-sm text-foreground outline-none focus:border-foreground/30"
              />
              {error ? <p className="text-xs text-red-600">{error}</p> : null}
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={saving}
                  onClick={(event) => void saveRename(event)}
                  className="text-xs font-semibold text-foreground disabled:opacity-60"
                >
                  {saving ? "Saving…" : "Save"}
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    setRenaming(false);
                    setError(null);
                  }}
                  className="text-xs font-medium text-muted-strong disabled:opacity-60"
                >
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <div className="py-1">
              {showRename ? (
                <button
                  type="button"
                  role="menuitem"
                  disabled={disabled}
                  onClick={startRename}
                  className="block w-full px-3 py-2 text-left text-sm font-medium text-foreground hover:bg-accent-soft/50 disabled:opacity-60"
                >
                  Rename
                </button>
              ) : null}
              {showDownload ? (
                <button
                  type="button"
                  role="menuitem"
                  disabled={disabled || downloading}
                  onClick={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    setOpen(false);
                    onDownload?.();
                  }}
                  className="block w-full px-3 py-2 text-left text-sm font-medium text-foreground hover:bg-accent-soft/50 disabled:opacity-60"
                >
                  {downloading ? "Downloading…" : "Download"}
                </button>
              ) : null}
              {onAddToSpace ? <button type="button" role="menuitem" onClick={(event) => { event.stopPropagation(); setOpen(false); onAddToSpace(); }} className="block w-full px-3 py-2 text-left text-sm font-medium text-foreground hover:bg-accent-soft/50">Add to Space</button> : null}
              {onRemoveFromSpace ? <button type="button" role="menuitem" onClick={(event) => { event.stopPropagation(); setOpen(false); onRemoveFromSpace(); }} className="block w-full px-3 py-2 text-left text-sm font-medium text-foreground hover:bg-accent-soft/50">Remove from Space</button> : null}
              <button
                type="button"
                role="menuitem"
                disabled={disabled}
                onClick={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  setOpen(false);
                  onRemove();
                }}
                className="block w-full px-3 py-2 text-left text-sm font-medium text-foreground hover:bg-accent-soft/50 disabled:opacity-60"
              >
                Delete
              </button>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
