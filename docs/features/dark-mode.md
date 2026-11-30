# Feature: Dark mode

## Purpose

Let users switch the dashboard between light and dark themes, with brand dark backgrounds for the sidebar and main shell.

## Behaviour

- Header Moon / Sun control toggles theme
- Preference is stored in `localStorage` under `contexo-theme` (`light` | `dark`)
- First visit with no stored value follows `prefers-color-scheme`, otherwise defaults to light
- An inline `beforeInteractive` script applies the class before paint to avoid a light flash
- Active sidebar pill and category open buttons use lavender accent with **dark** text (`#111111`) for contrast
- Dark-mode category cards use unified `#1A1A1A` fills (not pastels); count/icon chips use `foreground/10`

## Colors (dark)

| Token | Value | Role |
|-------|-------|------|
| `--sidebar` | `#0A0A0A` | Sidebar / shell chrome |
| `--background` | `#0A0A0A` | Dashboard / main column |
| `--surface` | `#0A0A0A` | Panels, inputs, header controls |
| `--card-*` / `--folder` | `#1A1A1A` | Category / folder boxes |
| `--notch-fill` | `#0A0A0A` | Category card notch (matches surface) |
| `--foreground` | `#f5f5f5` | Primary text |
| `--accent` | `#e6e0fb` | Lavender accent (dark ink on top) |

Light palette remains the existing `:root` tokens in `globals.css` (including pastel `--card-*`).

## High-level implementation

- Class-based theme: `.dark` on `<html>`
- Tokens: `apps/web/src/app/globals.css`
- Helpers: `apps/web/src/lib/theme.ts`
- Toggle: `apps/web/src/components/dashboard-header.tsx`
- Anti-flash: `apps/web/src/app/layout.tsx` (`next/script` `beforeInteractive`)
- Nav / cards: `sidebar-nav.tsx`, `category-card.tsx`

## Known limitations

- Extension popup uses the web light tokens only; it does not follow dashboard dark mode

## Future improvements

- Optional “system” explicit mode in the UI
- Dark-mode-aware extension popup
