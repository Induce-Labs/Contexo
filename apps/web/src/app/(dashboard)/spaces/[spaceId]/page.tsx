import { Suspense } from "react";

import { SpaceWorkspace } from "@/components/spaces/SpaceWorkspace";

async function SpaceContent({ params }: { params: Promise<{ spaceId: string }> }) {
  const { spaceId } = await params;
  return <SpaceWorkspace spaceId={spaceId} />;
}

export default function SpacePage({ params }: { params: Promise<{ spaceId: string }> }) {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading Collection…</p>}>
      <SpaceContent params={params} />
    </Suspense>
  );
}
