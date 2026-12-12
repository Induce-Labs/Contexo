import { Suspense } from "react";
import { NotionPage } from "@/components/connections/NotionPage";

async function PageContent({ params }: { params: Promise<{ itemId: string }> }) {
  const { itemId } = await params;
  return <NotionPage itemId={itemId} />;
}
export default function Page({ params }: { params: Promise<{ itemId: string }> }) {
  return <Suspense fallback={<p>Loading…</p>}><PageContent params={params} /></Suspense>;
}
