"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { AccountMenu } from "@/components/account-menu";
import { MoonIcon, SearchIcon, SunIcon } from "@/components/icons";
import { getActiveTheme, toggleTheme, type ThemeMode } from "@/lib/theme";
import { UpdatesBell } from "@/components/connections/UpdatesBell";

const SEARCH_DEBOUNCE_MS = 250;
const DEFAULT_RETURN_PATH = "/recents";

function currentLocationHref(pathname: string, searchParams: URLSearchParams): string {
  const query = searchParams.toString();
  return query ? `${pathname}?${query}` : pathname;
}

export function DashboardHeader() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [theme, setThemeState] = useState<ThemeMode>("light");
  const [query, setQuery] = useState("");
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const returnPathRef = useRef(DEFAULT_RETURN_PATH);
  const wasOnSearchRef = useRef(false);

  useEffect(() => {
    setThemeState(getActiveTheme());
  }, []);

  useEffect(() => {
    if (pathname === "/search") {
      setQuery(searchParams.get("q") ?? "");
      wasOnSearchRef.current = true;
      return;
    }
    returnPathRef.current = currentLocationHref(pathname, searchParams);
    if (wasOnSearchRef.current) {
      setQuery("");
      wasOnSearchRef.current = false;
    }
  }, [pathname, searchParams]);

  useEffect(() => {
    return () => {
      if (debounceRef.current) {
        clearTimeout(debounceRef.current);
      }
    };
  }, []);

  function leaveSearch() {
    const target = returnPathRef.current || DEFAULT_RETURN_PATH;
    router.replace(target.startsWith("/search") ? DEFAULT_RETURN_PATH : target);
  }

  function goToSearch(next: string, mode: "replace" | "push") {
    const trimmed = next.trim();
    if (!trimmed) {
      leaveSearch();
      return;
    }
    if (pathname !== "/search") {
      returnPathRef.current = currentLocationHref(pathname, searchParams);
    }
    const href = `/search?q=${encodeURIComponent(trimmed)}`;
    if (mode === "replace") {
      router.replace(href);
      return;
    }
    router.push(href);
  }

  function onQueryChange(next: string) {
    setQuery(next);
    if (debounceRef.current) {
      clearTimeout(debounceRef.current);
    }
    debounceRef.current = setTimeout(() => {
      goToSearch(next, "replace");
    }, SEARCH_DEBOUNCE_MS);
  }

  function onSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (debounceRef.current) {
      clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
    const next = query.trim();
    if (!next) {
      leaveSearch();
      return;
    }
    goToSearch(next, "push");
  }

  function onToggleTheme() {
    setThemeState(toggleTheme());
  }

  const isDark = theme === "dark";
  const showSearch = ["/recents", "/categories", "/spaces", "/search"].some((p) => pathname === p || pathname.startsWith(`${p}/`));

  return (
    // Without a search box the buttons need no row of their own: they sit in the corner and the page starts beside them.
    <header className={`flex items-center gap-3 pb-6 pt-1 ${showSearch ? "mx-auto w-full max-w-[1208px]" : "md:absolute md:right-8 md:top-6 md:z-30 md:p-0"}`}>
      {showSearch ? <form className="relative flex min-w-0 flex-1 items-center" onSubmit={onSearch}>
        <span className="pointer-events-none absolute left-4 z-10 text-muted">
          <SearchIcon className="h-4 w-4" />
        </span>
        <input
          type="search"
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          placeholder="Search your saved items"
          aria-label="Search your saved items"
          className="h-11 w-full rounded-full border border-border bg-glass pl-11 pr-4 text-[15px] text-foreground outline-none backdrop-blur-xl placeholder:text-muted focus:border-foreground/30"
        />
      </form> : <div className="flex-1" />}

      <div className="flex shrink-0 items-center gap-2">
        <UpdatesBell />
        <button
          type="button"
          onClick={onToggleTheme}
          className="flex h-11 w-11 items-center justify-center rounded-full border border-border bg-glass text-foreground backdrop-blur-xl"
          aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
          aria-pressed={isDark}
        >
          {isDark ? <SunIcon className="h-4 w-4" /> : <MoonIcon className="h-4 w-4" />}
        </button>

        <AccountMenu />
      </div>
    </header>
  );
}
