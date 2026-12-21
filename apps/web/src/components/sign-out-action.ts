"use server";

import { auth } from "@/lib/auth/server";
import { stagingAuthFromHeaders } from "@/lib/auth/prototype-server";

export async function signOutAction(): Promise<void> {
  const selfHosted = await stagingAuthFromHeaders();
  if (selfHosted) await selfHosted.prototype.api.signOut({ headers: selfHosted.requestHeaders });
  else await auth.signOut();
}
