import { NextResponse } from "next/server";

const HANDLE = /^[A-Za-z0-9_]{1,15}$/;

function largerAvatar(url: string): string {
  return url.replace(/_(normal|mini|bigger)(\.[a-z0-9]+)$/i, "_400x400$2");
}

function profilePhoto(value: unknown): string | null {
  if (typeof value !== "string" || value.length > 2000) {
    return null;
  }
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  if (
    parsed.protocol !== "https:" ||
    !(host === "pbs.twimg.com" || host.endsWith(".twimg.com")) ||
    !parsed.pathname.includes("/profile_images/")
  ) {
    return null;
  }
  return largerAvatar(parsed.toString());
}

async function fetchAvatar(handle: string): Promise<string> {
  const endpoint = `https://api.fxtwitter.com/${handle}`;
  let lastError: Error | null = null;

  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const response = await fetch(endpoint, {
        redirect: "follow",
        headers: { Accept: "application/json" },
      });
      let finalHost = "";
      try {
        finalHost = new URL(response.url).hostname;
      } catch {
        finalHost = "";
      }
      if (finalHost !== "api.fxtwitter.com") {
        throw new Error(
          `X profile lookup for @${handle} left api.fxtwitter.com and ended on ${finalHost || "an unknown host"}.`,
        );
      }
      const body = await response.text();
      if (!response.ok) {
        throw new Error(
          `X profile lookup for @${handle} failed with status ${response.status}: ${body.slice(0, 200)}`,
        );
      }
      let parsed: unknown;
      try {
        parsed = JSON.parse(body);
      } catch {
        throw new Error(`X profile lookup for @${handle} did not return JSON.`);
      }
      const avatar =
        parsed && typeof parsed === "object" && "user" in parsed
          ? profilePhoto((parsed as { user?: { avatar_url?: unknown } }).user?.avatar_url)
          : null;
      if (!avatar) {
        throw new Error(`X profile lookup for @${handle} did not include a profile photo.`);
      }
      return avatar;
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error));
      console.warn(
        JSON.stringify({
          event: "x_profile_photo_failed",
          attempt,
          handle,
          message: lastError.message,
        }),
      );
    }
  }

  throw lastError ?? new Error(`X profile lookup failed for @${handle}.`);
}

export async function GET(request: Request): Promise<Response> {
  const handle = new URL(request.url).searchParams.get("handle")?.trim() ?? "";
  if (!HANDLE.test(handle)) {
    return NextResponse.json(
      {
        error: {
          code: "invalid_handle",
          message: "X username must be 1-15 letters, numbers, or underscores.",
        },
      },
      { status: 400 },
    );
  }

  try {
    const photo = await fetchAvatar(handle);
    return NextResponse.json(
      { username: `@${handle}`, photo },
      { headers: { "Cache-Control": "private, max-age=3600" } },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "X profile lookup failed.";
    return NextResponse.json(
      { error: { code: "profile_unavailable", message } },
      { status: 502 },
    );
  }
}
