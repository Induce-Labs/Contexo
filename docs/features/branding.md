# Feature: Branding assets (logo, favicon, extension icons)

## Purpose

Use the Contexo purple folder logo as the product mark across the web dashboard, browser favicons, and Chrome extension toolbar/store icons.

## High-level implementation

- Master asset: `apps/web/public/logo.png` (transparent PNG after processing)
- UI mark: `apps/web/public/logo-mark.png` (256×256, used in sidebar / mobile nav)
- Web favicons: `apps/web/public/favicon-32.png`, `apple-touch-icon.png`, plus Next App Router `apps/web/src/app/icon.png` and `apple-icon.png`
- Extension icons: `apps/extension/public/icons/icon-{16,32,48,128}.png`, wired in `manifest.config.ts` (`icons` + `action.default_icon`)
- Popup header uses `chrome.runtime.getURL("icons/icon-48.png")`

Regenerate all derived sizes from the master logo:

```bash
node scripts/generate-brand-icons.mjs
```

The script removes the near-black studio background (alpha), then exports square PNGs with `fit: "contain"` so the landscape folder is not stretched.

## Architecture decisions

- Prefer PNG + alpha over `.ico` so the mark sits cleanly on light and dark chrome
- Keep a small `logo-mark.png` for dashboard chrome instead of serving the full-resolution master
- Extension icon paths omit the `public/` prefix (`icons/...`) so Vite/CRXJS copies them to `dist/icons/`

## API / schema / config

No API or schema changes. No new environment variables.

## Dependencies

- `sharp` (used by `scripts/generate-brand-icons.mjs`)

## Security notes

- Branding assets are static public files only; no secrets or user content

## Known limitations

- Very small sizes (16×16) soften fine glass highlights; acceptable for toolbar/favicon use
- Re-running the generator on an already-transparent master is safe; restore a studio-black original first if you need to re-cut the matte

## Future improvements

- Add an SVG or simplified flat mark optimized for 16px
- Wire the same mark into PWA / install manifest if added later
