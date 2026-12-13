import { CategoryCard } from "@/components/category-card";
import { CATEGORIES } from "@/lib/categories";

export default function CategoriesPage() {
  return (
    <div className="w-full">
      <header className="mb-8">
        <h1 className="text-[40px] font-bold leading-none text-foreground">
          Collection
        </h1>
        <p className="mt-3 text-sm text-muted">
          Browse your saved content library by format.
        </p>
      </header>

      <div className="cx-grid">
        <CategoryCard category={{ id: "imported-folders", name: "Imported folders", description: "Folders from Google Drive and databases from Notion, kept together.", previewLabels: ["Drive", "Notion", "Folders"], tone: "drive" }} />
        {CATEGORIES.map((category) => (
          <CategoryCard key={category.id} category={category} />
        ))}
      </div>
    </div>
  );
}
