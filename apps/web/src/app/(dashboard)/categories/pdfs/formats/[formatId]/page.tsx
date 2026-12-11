import { Suspense } from "react";
import { FormatItems } from "@/components/uploads/FormatItems";

async function Content({ params }: { params: Promise<{ formatId: string }> }) {
  const { formatId } = await params;
  return <FormatItems group={formatId} />;
}

export default function Page({ params }: { params: Promise<{ formatId: string }> }) {
  return <Suspense fallback={<p>Loading…</p>}><Content params={params}/></Suspense>;
}
