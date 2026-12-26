import { Suspense } from "react";

import { ItemDetailView } from "@/components/items/ItemDetailView";

async function ItemContent({ params }: { params: Promise<{ itemId: string }> }) {
  const { itemId } = await params;
  return <ItemDetailView key={itemId} itemId={itemId} />;
}

export default function ItemPage({ params }: { params: Promise<{ itemId: string }> }) {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading item…</p>}>
      <ItemContent params={params} />
    </Suspense>
  );
}
