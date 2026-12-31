"use client";

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

type Box = { x: number; y: number; width: number; height: number };

const boxOf = (button: HTMLElement): Box => ({ x: button.offsetLeft, y: button.offsetTop, width: button.offsetWidth, height: button.offsetHeight });

/**
 * A group of toggle buttons with one highlight that glides to the button under the pointer.
 * It rests behind the chosen one (`aria-pressed`), so every glide starts from there.
 */
export function GlideGroup({ label, selected, className, highlight, children }: {
  label: string; selected: string; className: string; highlight: string; children: ReactNode;
}) {
  const group = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState<Box | null>(null);

  function rest() {
    const chosen = group.current?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (chosen) setBox(boxOf(chosen));
  }
  useLayoutEffect(rest, [selected]);

  function follow(target: EventTarget) {
    const button = (target as HTMLElement).closest("button");
    if (button) setBox(boxOf(button));
  }

  return (
    <div ref={group} role="group" aria-label={label} className={`relative isolate ${className}`}
      onPointerOver={(event) => follow(event.target)} onPointerLeave={rest}
      onFocus={(event) => follow(event.target)} onBlur={rest}>
      {box ? (
        <span aria-hidden
          className={`pointer-events-none absolute left-0 top-0 -z-10 transition-[transform,width] duration-[350ms] ease-[cubic-bezier(.3,1.25,.5,1)] motion-reduce:transition-none ${highlight}`}
          style={{ width: box.width, height: box.height, transform: `translate(${box.x}px, ${box.y}px)` }} />
      ) : null}
      {children}
    </div>
  );
}
