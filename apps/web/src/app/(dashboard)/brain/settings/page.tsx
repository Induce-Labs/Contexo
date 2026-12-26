import { redirect } from "next/navigation";
import { BrainConsent } from "@/components/brain/BrainConsent";
import { brainAiOffered } from "@/lib/features";

export default function BrainSettingsPage() {
  // An old bookmark leads to Brain rather than to an opt-in that is not offered.
  if (!brainAiOffered) redirect("/brain");
  return <BrainConsent />;
}
