import { FolderContents } from "@/components/folder-contents";

export function TextsWorkspace({ categoryName }: { categoryName: string }) {
  return <FolderContents mode="category" categoryId="texts" initialName={categoryName} />;
}
