/** One title block for every dashboard page: title, one line under it, an optional action, then a hairline. */
export function PageHeader({ title, description, action }: { title: string; description: string; action?: React.ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-4 border-b border-border pb-6">
      <div>
        <h1 className="text-[35px] font-semibold leading-tight tracking-[-0.035em] text-foreground">{title}</h1>
        <p className="mt-1.5 text-[15px] text-muted">{description}</p>
      </div>
      {action}
    </header>
  );
}
