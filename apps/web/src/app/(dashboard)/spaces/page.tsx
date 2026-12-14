import { CreateSpaceForm } from "@/components/spaces/CreateSpaceForm";
import { SpacesList } from "@/components/spaces/SpacesList";

export default function SpacesPage() {
  return <div className="w-full">
    <header className="mb-8 flex flex-wrap items-start justify-between gap-4"><div><h1 className="text-[40px] font-bold leading-none text-foreground">Spaces</h1><p className="mt-3 text-sm text-muted">Group saved items around a project or purpose.</p></div><CreateSpaceForm /></header>
    <SpacesList />
  </div>;
}
