import { CreateSpaceForm } from "@/components/spaces/CreateSpaceForm";
import { SpacesList } from "@/components/spaces/SpacesList";
import { PageHeader } from "@/components/ui/PageHeader";
import { StoredViewSwitch } from "@/components/ui/ViewSwitch";

export default function SpacesPage() {
  return (
    <div className="w-full">
      <PageHeader title="Collections" description="Group saved items around a project or purpose." action={<div className="flex flex-wrap items-center gap-2.5"><StoredViewSwitch storageKey="collections" /><CreateSpaceForm /></div>} />
      <SpacesList />
    </div>
  );
}
