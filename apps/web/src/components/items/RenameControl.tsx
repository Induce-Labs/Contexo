"use client";

import { useState } from "react";

export function RenameControl({
  itemId,
  currentName,
  disabled,
  onRename,
}: {
  itemId: string;
  currentName: string;
  disabled?: boolean;
  onRename: (nextName: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(currentName);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function openEditor() {
    setValue(currentName);
    setError(null);
    setEditing(true);
  }

  async function save() {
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
      setEditing(false);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onRename(next);
      setEditing(false);
    } catch (renameError) {
      setError(renameError instanceof Error ? renameError.message : "Could not rename this item.");
    } finally {
      setSaving(false);
    }
  }

  if (!editing) {
    return (
      <button
        type="button"
        disabled={disabled}
        onClick={openEditor}
        className="text-xs font-medium text-muted-strong hover:text-foreground disabled:opacity-60"
      >
        Rename
      </button>
    );
  }

  return (
    <form
      className="flex min-w-0 flex-1 flex-col gap-1"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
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
          type="submit"
          disabled={saving}
          className="text-xs font-semibold text-foreground disabled:opacity-60"
        >
          {saving ? "Saving…" : "Save"}
        </button>
        <button
          type="button"
          disabled={saving}
          onClick={() => setEditing(false)}
          className="text-xs font-medium text-muted-strong disabled:opacity-60"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
