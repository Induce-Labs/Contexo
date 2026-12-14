"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/** Column count from the container's own width, so it works in any page layout. */
function useColumnCount(ref: React.RefObject<HTMLDivElement | null>): number {
  const [count, setCount] = useState(3);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      // Same ~250px minimum column as .cx-grid, so cards are one size across the app.
      setCount(Math.max(1, Math.floor((entry.contentRect.width + 20) / 270)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return count;
}

/**
 * Asymmetric layout: items are dealt left-to-right into columns (newest stay on top)
 * and each card keeps its natural height, so short cards let the next one sit right below.
 */
export function Masonry<T>({ items, children }: { items: T[]; children: (item: T) => ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const count = useColumnCount(ref);
  const columns = Array.from({ length: count }, (_, column) => items.filter((_, index) => index % count === column));
  return (
    <div ref={ref} className="flex items-start gap-5">
      {columns.map((column, index) => (
        <div key={index} className="flex min-w-0 flex-1 flex-col gap-5">
          {column.map(children)}
        </div>
      ))}
    </div>
  );
}
