import { redirect } from "next/navigation";
import { Suspense } from "react";
import { BrainWorkspace } from "@/components/brain/BrainWorkspace";

async function BrainContent({ params }: { params: Promise<{ spaceId: string }> }) {
  const { spaceId } = await params;
  // With the unified graph on, there is one Brain: a Space's link opens it with that Space chosen.
  if (process.env.NEXT_PUBLIC_BRAIN_UNIFIED_GRAPH === "true") redirect(`/brain?space=${encodeURIComponent(spaceId)}`);
  return <BrainWorkspace key={spaceId} spaceId={spaceId} />;
}

export default function BrainPage({ params }: { params: Promise<{ spaceId: string }> }) {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading Brain…</p>}>
      <BrainContent params={params} />
    </Suspense>
  );
}
