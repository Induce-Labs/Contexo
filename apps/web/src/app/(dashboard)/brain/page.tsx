import { Suspense } from "react";
import { BrainSpaces } from "@/components/brain/BrainSpaces";
import { UnifiedBrain } from "@/components/brain/UnifiedBrain";

async function Unified({ searchParams }: { searchParams: Promise<{ space?: string }> }) {
  const { space } = await searchParams;
  return <UnifiedBrain initialSpace={typeof space === "string" ? space : undefined} />;
}

export default function BrainPage({ searchParams }: { searchParams: Promise<{ space?: string }> }) {
  // Off unless built with the flag; the per-Space pages are unchanged either way.
  if (process.env.NEXT_PUBLIC_BRAIN_UNIFIED_GRAPH !== "true") return <BrainSpaces />;
  return <Suspense fallback={<p className="text-sm text-muted">Loading Brain…</p>}><Unified searchParams={searchParams} /></Suspense>;
}
