"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { BrainIcon, ChipIcon, LayersIcon, LinkIcon, RecentsIcon } from "@/components/icons";

const NAV_ITEMS = [
  { href: "/recents", label: "Added Items", Icon: RecentsIcon },
  { href: "/spaces", label: "Collections", Icon: LayersIcon },
  { href: "/brain", label: "Brain", Icon: BrainIcon },
  { href: "/connections", label: "Connections", Icon: LinkIcon },
  { href: "/mcp", label: "MCP", Icon: ChipIcon },
] as const;

function isActive(pathname: string, href: string): boolean {
  // The type pages live under /categories but are part of Added Items.
  if (href === "/recents") {
    return pathname === "/" || pathname.startsWith("/recents") || pathname.startsWith("/categories");
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function SidebarNav() {
  const pathname = usePathname();
  // One highlight glides between tabs. It appears where the pointer arrives, so it only slides once shown.
  const [hover, setHover] = useState({ top: 0, shown: false, gliding: false });
  const follow = (tab: HTMLElement) => setHover((now) => ({ top: tab.offsetTop, shown: true, gliding: now.shown }));
  const leave = () => setHover((now) => ({ ...now, shown: false }));

  return (
    <nav className="relative flex flex-1 flex-col gap-1 px-3" aria-label="Main" onPointerLeave={leave}
      onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) leave(); }}>
      <span
        aria-hidden
        className={`pointer-events-none absolute inset-x-3 top-0 h-9 rounded-lg bg-accent-soft motion-reduce:transition-none ${
          hover.gliding ? "transition-[transform,opacity] duration-[350ms] ease-[cubic-bezier(.3,1.25,.5,1)]" : "transition-opacity duration-200"
        } ${hover.shown ? "opacity-100" : "opacity-0"}`}
        style={{ transform: `translateY(${hover.top}px)` }}
      />
      <p className="mb-3 px-3 text-[11px] font-semibold uppercase tracking-[0.09em] text-muted">
        Workspace
      </p>
      {NAV_ITEMS.map((item) => {
        const active = isActive(pathname, item.href);
        const Icon = item.Icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            onPointerEnter={(event) => follow(event.currentTarget)}
            onFocus={(event) => follow(event.currentTarget)}
            className={`relative flex h-9 items-center gap-3 rounded-lg px-3 text-[15px] tracking-[-0.01em] transition-colors ${
              active
                ? "bg-accent-soft font-medium text-foreground"
                : "text-muted-strong hover:text-foreground"
            }`}
            aria-current={active ? "page" : undefined}
          >
            <Icon className="h-[18px] w-[18px] shrink-0" />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function SidebarNavFallback() {
  return (
    <nav className="flex flex-1 flex-col gap-1 px-3" aria-label="Main">
      <p className="mb-3 px-3 text-[11px] font-semibold uppercase tracking-[0.09em] text-muted">
        Workspace
      </p>
      {NAV_ITEMS.map((item) => {
        const Icon = item.Icon;
        return (
          <span
            key={item.href}
            className="flex h-9 items-center gap-3 px-3 text-[15px] text-muted"
          >
            <Icon className="h-[18px] w-[18px] shrink-0" />
            {item.label}
          </span>
        );
      })}
    </nav>
  );
}
