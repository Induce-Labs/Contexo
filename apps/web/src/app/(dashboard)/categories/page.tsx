import { redirect } from "next/navigation";

/** The library by type is now part of Added Items. */
export default function CategoriesPage() {
  redirect("/recents");
}
