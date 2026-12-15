import type { ReactNode } from "react";

/** Google Drive's three-colour mark. */
export function DriveLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 87.3 78" className={className} aria-hidden>
      <path d="m6.6 66.85 3.85 6.65c.8 1.4 1.95 2.5 3.3 3.3L27.5 53H0c0 1.55.4 3.1 1.2 4.5z" fill="#0066da" />
      <path d="M43.65 25 29.9 1.2c-1.35.8-2.5 1.9-3.3 3.3L1.2 48.5A9.06 9.06 0 0 0 0 53h27.5z" fill="#00ac47" />
      <path d="M73.55 76.8c1.35-.8 2.5-1.9 3.3-3.3l1.6-2.75 7.65-13.25c.8-1.4 1.2-2.95 1.2-4.5H59.8l5.85 11.5z" fill="#ea4335" />
      <path d="M43.65 25 57.4 1.2C56.05.4 54.5 0 52.9 0H34.4c-1.6 0-3.15.45-4.5 1.2z" fill="#00832d" />
      <path d="M59.8 53H27.5L13.75 76.8c1.35.8 2.9 1.2 4.5 1.2h50.8c1.6 0 3.15-.45 4.5-1.2z" fill="#2684fc" />
      <path d="M73.4 26.5 60.7 4.5c-.8-1.4-1.95-2.5-3.3-3.3L43.65 25 59.8 53h27.45c0-1.55-.4-3.1-1.2-4.5z" fill="#ffba00" />
    </svg>
  );
}

/** Notion's "N" cube mark. */
export function NotionLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 100 100" className={className} aria-hidden>
      <rect x="8" y="8" width="84" height="84" rx="16" fill="#ffffff" stroke="#111111" strokeWidth="6" />
      <path d="M32 72V30l6-2 26 34V30l8-1v41l-7 2-25-33v33z" fill="#111111" />
    </svg>
  );
}

/**
 * Connection card: a soft corner highlight in the service's colour and its logo large,
 * faint and blurred behind the content, so the card says which service it is at a glance.
 */
export function ConnectionCard({ tone, logo, children }: { tone: "drive" | "notion"; logo: ReactNode; children: ReactNode }) {
  return (
    <section
      className="cx-glow relative flex h-full min-w-0 flex-col overflow-hidden rounded-[26px] border border-border bg-surface p-6 shadow-[0_22px_40px_-30px_var(--card-shadow)]"
      style={{ "--c": `var(--fmt-${tone})` } as React.CSSProperties}
    >
      <span className="pointer-events-none absolute -bottom-10 -right-10 h-56 w-56 rotate-[-12deg] opacity-[0.09] blur-[2px]" aria-hidden>
        {logo}
      </span>
      <div className="relative flex flex-1 flex-col">{children}</div>
    </section>
  );
}
