import type { ReactNode } from "react";

export function CardCaption({ children }: { children: ReactNode }) {
  return (
    <p className="min-h-14 flex-1 break-words px-3 py-2 text-sm font-semibold leading-5 text-foreground">
      {children}
    </p>
  );
}
