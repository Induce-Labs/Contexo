"use server";

import { redirect } from "next/navigation";

import { dashboardSignInPath, verifyEmailPath } from "@/lib/auth/redirects";
import { auth } from "@/lib/auth/server";
import { stagingAuthFromHeaders } from "@/lib/auth/prototype-server";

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
    } catch {
      return { error: "Could not sign in. Check your email and password or use your existing Google sign-in." };
    }
    redirect(next);
  }

  const { data, error } = await auth.signIn.email({ email, password });
  if (error) {
    return { error: error.message || "Failed to sign in. Try again." };
  }

  redirect(data?.user.emailVerified === false ? verifyEmailPath(next) : next);
}
