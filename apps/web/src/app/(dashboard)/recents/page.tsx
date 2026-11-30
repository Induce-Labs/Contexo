export default function RecentsPage() {
  return (
    <div className="mx-auto w-full max-w-5xl">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">
          Recents
        </h1>
        <p className="mt-3 text-sm text-muted">
          Recently saved items across categories. This is a view of existing items, not a
          separate copy.
        </p>
      </header>

      <div className="rounded-[24px] border border-dashed border-border bg-surface px-6 py-16 text-center shadow-[0_8px_30px_rgba(0,0,0,0.03)]">
        <p className="text-sm text-muted">No recent items yet.</p>
      </div>
    </div>
  );
}
