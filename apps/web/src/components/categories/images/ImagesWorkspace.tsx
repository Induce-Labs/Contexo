"use client";

import { useState } from "react";
import { FolderContents } from "@/components/folder-contents";
import { UploadFiles } from "@/components/uploads/UploadFiles";

export function ImagesWorkspace({ categoryName }: { categoryName: string }) {
  const [version, setVersion] = useState(0);
  return <FolderContents mode="category" categoryId="images" initialName={categoryName} refreshVersion={version} headerAction={<UploadFiles images onComplete={() => setVersion(current => current + 1)} />} />;
}
