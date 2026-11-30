import { displayImageSrc } from "@/lib/item-fields";

export function LinkMediaFrame({
  src,
  alt,
  badge,
  fallback,
  onError,
}: {
  src: string | null;
  alt: string;
  badge?: string | null;
  fallback: string;
  onError?: () => void;
}) {
  return (
    <div className="relative aspect-video w-full overflow-hidden bg-[#ececec]">
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element -- remote preview URL stored at save time
        <img
          src={displayImageSrc(src)}
          alt={alt}
          className="absolute inset-0 h-full w-full object-cover"
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={onError}
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center px-3 text-center text-sm font-semibold text-foreground">
          {fallback}
        </div>
      )}
      {badge ? (
        <span className="absolute left-2.5 top-2.5 rounded-md bg-black/45 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-white">
          {badge}
        </span>
      ) : null}
    </div>
  );
}
