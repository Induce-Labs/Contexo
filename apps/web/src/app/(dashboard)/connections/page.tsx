import { CONNECTION_PROVIDERS } from "@/lib/connections";

export default function ConnectionsPage() {
  return (
    <div className="mx-auto w-full max-w-5xl">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">
          Connections
        </h1>
        <p className="mt-3 text-sm text-muted">
          Connect cloud and knowledge apps, then sync only the folders or files you choose.
        </p>
      </header>

      <div className="grid gap-4 sm:grid-cols-2">
        {CONNECTION_PROVIDERS.map((provider) => (
          <div
            key={provider.id}
            className="rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]"
          >
            <div className="flex items-start justify-between gap-3">
              <h2 className="text-base font-semibold text-foreground">{provider.name}</h2>
              <span className="rounded-full bg-accent-soft px-3 py-1 text-xs font-medium text-muted-strong">
                Not connected
              </span>
            </div>
            <p className="mt-3 text-sm text-muted">
              Sync selected content into Contexo. Disconnecting later keeps already-synced
              items.
            </p>
            <button
              type="button"
              className="mt-5 rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-foreground disabled:opacity-50"
              disabled
              title="Connection flow ships with provider integration work"
            >
              Connect
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
