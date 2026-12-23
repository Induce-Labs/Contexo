"use server";

import { redirect } from "next/navigation";

import { safeInternalPath, verifyEmailPath } from "@/lib/auth/redirects";
import { auth } from "@/lib/auth/server";
import { stagingAuthFromHeaders } from "@/lib/auth/prototype-server";

export async function signUpWithEmail(
  _prevState: { error: string } | null,
  formData: FormData,
) {
  if (await stagingAuthFromHeaders()) {
    return { error: "New email and password signup is temporarily unavailable. Sign in with Google to create an account." };
  }
  const name = String(formData.get("name") ?? "").trim();
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const next = safeInternalPath(String(formData.get("next") ?? ""));

  if (!name || !email || !password) {
    return { error: "Name, email, and password are required." };
  }
  if (password.length < 8) {
    return { error: "Password must be at least 8 characters." };
  }

  const { error } = await auth.signUp.email({
    email,
    name,
    password,
  });

  if (error) {
    // Better Auth codes: USER_ALREADY_EXISTS / USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL.
    if (error.code?.startsWith("USER_ALREADY_EXISTS")) {
      return { error: "An account with this email is already in use. Sign in instead, with Google if you created it that way." };
    }
    return { error: error.message || "Failed to create account." };
  }

  redirect(verifyEmailPath(next));
}
