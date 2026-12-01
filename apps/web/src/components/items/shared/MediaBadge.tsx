export function MediaBadge({ label }: { label?: string | null }) {
  if (!label) {
    return null;
  }
  return (
    <span className="absolute left-2.5 top-2.5 z-[1] rounded-md bg-black/45 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-white">
      {label}
    </span>
  );
}
