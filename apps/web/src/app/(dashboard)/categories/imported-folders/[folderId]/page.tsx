import { Suspense } from "react";
import { ImportedFolders } from "@/components/ImportedFolders";

async function FolderContent({ params }: { params: Promise<{ folderId: string }> }) {
  const { folderId } = await params;
  return <ImportedFolders folderId={folderId} />;
}

export default function ImportedFolderPage({ params }: { params: Promise<{ folderId: string }> }) {
  return <Suspense fallback={<p className="text-sm text-muted">Loading folder…</p>}><FolderContent params={params} /></Suspense>;
}
