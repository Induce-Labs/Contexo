import { Suspense } from "react";

import { SearchResults } from "@/components/search-results";

export default function SearchPage() {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Searching…</p>}>
      <SearchResults />
    </Suspense>
  );
}
