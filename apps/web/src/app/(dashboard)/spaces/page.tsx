import { CreateSpaceForm } from "@/components/spaces/CreateSpaceForm";
import { SpacesList } from "@/components/spaces/SpacesList";

export default function SpacesPage() {
  return <div className="mx-auto w-full max-w-5xl rounded-[28px] bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)] md:p-8">
    <header className="mb-8 flex flex-wrap items-start justify-between gap-4"><div><h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">Spaces</h1><p className="mt-3 text-sm text-muted">Group saved items around a project or purpose.</p></div><CreateSpaceForm /></header>
    <SpacesList />
  </div>;
}
