"use server";

import { redirect } from "next/navigation";

import { safeInternalPath, verifyEmailPath } from "@/lib/auth/redirects";
import { auth } from "@/lib/auth/server";

export async function signInWithEmail(
  _prevState: { error: string } | null,
  formData: FormData,
) {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const next = safeInternalPath(String(formData.get("next") ?? ""));

  if (!email || !password) {
    return { error: "Email and password are required." };
  }

  const { data, error } = await auth.signIn.email({ email, password });
  if (error) {
    return { error: error.message || "Failed to sign in. Try again." };
  }

  redirect(data?.user.emailVerified === false ? verifyEmailPath(next) : next);
}
