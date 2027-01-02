import { NextResponse } from "next/server";

import { fetchPublic, underDomain } from "@/lib/server/public-fetch";
import { withSession } from "@/lib/server/require-session";

const SLUG = /^[A-Za-z0-9_-]{2,100}$/;

const isLinkedInHost = underDomain("linkedin.com");
const isAllowedPhotoHost = underDomain("licdn.com", "linkedin.com");

function decodeEntities(value: string): string {
  return value
    .replace(/&amp;/g, "&")
    .replace(/&#0*38;/g, "&")
    .replace(/&quot;/g, '"');
}

function profilePhoto(html: string): string | null {
  const match =
    html.match(/property="og:image" content="([^"]+)"/i) ||
    html.match(/content="([^"]+)" property="og:image"/i);
  if (!match?.[1]) {
    return null;
  }
  const raw = decodeEntities(match[1]).trim();
  if (raw.length > 4000) {
    return null;
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || !isAllowedPhotoHost(parsed.hostname)) {
    return null;
  }
  return parsed.toString();
}

function profileName(html: string, slug: string): string {
  const match =
    html.match(/property="og:title" content="([^"]+)"/i) ||
    html.match(/content="([^"]+)" property="og:title"/i);
  if (match?.[1]) {
    const title = decodeEntities(match[1])
      .replace(/\s*[|·].*$/, "")
      .replace(/\s*-\s*LinkedIn\s*$/i, "")
      .replace(/\s+/g, " ")
      .trim();
    if (title && !/^linkedin$/i.test(title)) {
      return title.length > 120 ? `${title.slice(0, 117)}...` : title;
    }
  }
  return slug.replace(/-/g, " ");
}

export const GET = withSession(async (request) => {
  const slug = new URL(request.url).searchParams.get("slug")?.trim() ?? "";
  if (!SLUG.test(slug)) {
    return NextResponse.json(
      {
        error: {
          code: "invalid_slug",
          message: "LinkedIn profile slug must be 2-100 letters, numbers, underscores, or hyphens.",
        },
      },
      { status: 400 },
    );
  }

  const pageUrl = `https://www.linkedin.com/in/${slug}/`;
  try {
    const response = await fetchPublic(new URL(pageUrl), {
      allowHost: isLinkedInHost,
      maxBytes: 4 * 1024 * 1024,
      headers: {
        Accept: "text/html",
        "Accept-Language": "en-US,en;q=0.9",
        "User-Agent":
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      },
    });
    const { status } = response;
    const html = response.body.toString("utf8");
    // 999 (and similar bot walls) are expected. Do not throw into the folder UI.
    if (status === 999 || status < 200 || status >= 400) {
      console.warn(
        JSON.stringify({
          event: status === 404 ? "linkedin_profile_not_found" : "linkedin_profile_blocked",
          slug,
          status,
          htmlLength: html.length,
        }),
      );
      return NextResponse.json(
        { name: slug.replace(/-/g, " "), photo: null },
        { headers: { "Cache-Control": "private, max-age=300" } },
      );
    }
    return NextResponse.json(
      { name: profileName(html, slug), photo: profilePhoto(html) },
      { headers: { "Cache-Control": "private, max-age=3600" } },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "LinkedIn profile lookup failed.";
    console.warn(
      JSON.stringify({
        event: "linkedin_profile_failed",
        slug,
        message,
      }),
    );
    return NextResponse.json(
      { name: slug.replace(/-/g, " "), photo: null },
      { headers: { "Cache-Control": "private, max-age=300" } },
    );
  }
});
