"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { AccountMenu } from "@/components/account-menu";
import { MoonIcon, SearchIcon, SunIcon } from "@/components/icons";
import { getActiveTheme, toggleTheme, type ThemeMode } from "@/lib/theme";

export function DashboardHeader() {
  const router = useRouter();
  const [theme, setThemeState] = useState<ThemeMode>("light");
  const [query, setQuery] = useState("");

  useEffect(() => {
    setThemeState(getActiveTheme());
    if (window.location.pathname === "/search") {
      setQuery(new URLSearchParams(window.location.search).get("q") ?? "");
    }
  }, []);

  function onSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = query.trim();
    if (!next) {
      return;
    }
    router.push(`/search?q=${encodeURIComponent(next)}`);
  }

  function onToggleTheme() {
    setThemeState(toggleTheme());
  }

  const isDark = theme === "dark";

  return (
    <header className="flex items-center gap-4 px-2 pb-6 pt-1 md:px-0">
      <form className="relative flex min-w-0 flex-1 items-center" onSubmit={onSearch}>
        <span className="pointer-events-none absolute left-4 text-muted">
          <SearchIcon className="h-4 w-4" />
        </span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search your saved items"
          aria-label="Search your saved items"
          className="h-12 w-full rounded-full border border-border bg-surface pl-11 pr-4 text-sm text-foreground outline-none placeholder:text-muted focus:border-foreground/20"
        />
      </form>

      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          onClick={onToggleTheme}
          className="flex h-11 w-11 items-center justify-center rounded-full border border-border bg-surface text-foreground"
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
