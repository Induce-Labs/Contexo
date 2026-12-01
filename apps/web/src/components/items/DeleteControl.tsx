"use client";

export function DeleteControl({
  label,
  disabled,
  onDelete,
}: {
  label: string;
  disabled?: boolean;
  onDelete: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        onDelete();
      }}
      className="absolute right-2 top-2 z-20 rounded-full border border-border bg-surface px-2.5 py-1 text-xs font-semibold text-foreground shadow-sm hover:border-foreground/30 disabled:opacity-60"
    >
      Remove
    </button>
  );
}
