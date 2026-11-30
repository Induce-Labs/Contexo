import { CategoryCard } from "@/components/category-card";
import { CATEGORIES } from "@/lib/categories";

export default function CategoriesPage() {
  return (
    <div className="mx-auto w-full max-w-5xl rounded-[28px] bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)] md:p-8">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">
          Categories
        </h1>
        <p className="mt-3 text-sm text-muted">
          Browse your saved content library by predefined format.
        </p>
      </header>

      <div className="grid gap-4 sm:grid-cols-2">
        {CATEGORIES.map((category) => (
          <CategoryCard key={category.id} category={category} />
        ))}
      </div>
    </div>
  );
}
