"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { GridIcon, LinkIcon, RecentsIcon } from "@/components/icons";

const NAV_ITEMS = [
  { href: "/recents", label: "Recents", Icon: RecentsIcon },
  { href: "/categories", label: "Collection", Icon: GridIcon },
  { href: "/spaces", label: "Spaces", Icon: GridIcon },
  { href: "/brain", label: "Brain", Icon: GridIcon },
  { href: "/connections", label: "Connections", Icon: LinkIcon },
  { href: "/mcp", label: "MCP", Icon: LinkIcon },
] as const;

function isActive(pathname: string, href: string): boolean {
  if (href === "/categories") {
    return pathname === "/" || pathname === "/categories" || pathname.startsWith("/categories/");
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function SidebarNav() {
  const pathname = usePathname();

  return (
    <nav className="flex flex-1 flex-col gap-1 px-3" aria-label="Main">
      <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">
        Workspace
      </p>
      {NAV_ITEMS.map((item) => {
        const active = isActive(pathname, item.href);
        const Icon = item.Icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            className={`flex items-center gap-3 rounded-[13px] px-3.5 py-2.5 text-sm transition-colors ${
              active
                ? "bg-ink font-bold text-on-ink"
                : "font-medium text-muted-strong hover:bg-surface/60 hover:text-foreground"
            }`}
            aria-current={active ? "page" : undefined}
          >
            <Icon className="h-4 w-4 shrink-0" />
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
      <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">
        Workspace
      </p>
      {NAV_ITEMS.map((item) => {
        const Icon = item.Icon;
        return (
          <span
            key={item.href}
            className="flex items-center gap-3 rounded-full px-3.5 py-2.5 text-sm font-medium text-muted"
          >
            <Icon className="h-4 w-4 shrink-0" />
            {item.label}
          </span>
        );
      })}
    </nav>
  );
}
