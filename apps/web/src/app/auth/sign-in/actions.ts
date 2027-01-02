"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { dashboardSignInPath, verifyEmailPath } from "@/lib/auth/redirects";
import { auth } from "@/lib/auth/server";
import { stagingAuthFromHeaders } from "@/lib/auth/prototype-server";
import { clientAddress, signInAttempts, TOO_MANY_ATTEMPTS } from "@/lib/auth/sign-in-limit";

export async function signInWithEmail(
  _prevState: { error: string } | null,
  formData: FormData,
) {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const next = dashboardSignInPath(String(formData.get("next") ?? ""));

  if (!email || !password) {
    return { error: "Email and password are required." };
  }

  const selfHosted = await stagingAuthFromHeaders();
  if (selfHosted) {
    try {
      await selfHosted.prototype.api.signInEmail({ body: { email, password }, headers: selfHosted.requestHeaders });
    } catch (error) {
      // The limit itself is applied inside Better Auth, by signInLimitHooks.
      if ((error as { status?: unknown })?.status === "TOO_MANY_REQUESTS") return { error: TOO_MANY_ATTEMPTS };
      return { error: "Could not sign in. Check your email and password or use your existing Google sign-in." };
    }
    redirect(next);
  }

  const address = clientAddress(await headers());
  if (!signInAttempts.begin(address, email)) return { error: TOO_MANY_ATTEMPTS };
  const { data, error } = await auth.signIn.email({ email, password });
  if (error) {
    return { error: error.message || "Failed to sign in. Try again." };
  }
  signInAttempts.succeed(address, email);

  redirect(data?.user.emailVerified === false ? verifyEmailPath(next) : next);
}
