import { NextResponse } from "next/server";

const SLUG = /^[A-Za-z0-9_-]{2,100}$/;

function isLinkedInHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return host === "linkedin.com" || host.endsWith(".linkedin.com");
}

function isAllowedPhotoHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return (
    host === "media.licdn.com" ||
    host.endsWith(".licdn.com") ||
    isLinkedInHost(host)
  );
}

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

async function fetchProfile(slug: string): Promise<{ name: string; photo: string | null }> {
  const pageUrl = `https://www.linkedin.com/in/${slug}/`;
  let lastError: Error | null = null;

  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const response = await fetch(pageUrl, {
        redirect: "follow",
        headers: {
          Accept: "text/html",
          "Accept-Language": "en-US,en;q=0.9",
          "User-Agent":
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        },
      });
      let finalHost = "";
      try {
        finalHost = new URL(response.url).hostname;
      } catch {
        finalHost = "";
      }
      if (!isLinkedInHost(finalHost)) {
        throw new Error(
          `LinkedIn profile ${slug} left linkedin.com and ended on ${finalHost || "an unknown host"}.`,
        );
      }
      const html = await response.text();
      if (!response.ok) {
        throw new Error(
          `LinkedIn profile ${slug} failed with status ${response.status}: ${html.slice(0, 200)}`,
        );
      }
      return { name: profileName(html, slug), photo: profilePhoto(html) };
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error));
      console.warn(
        JSON.stringify({
          event: "linkedin_profile_failed",
          attempt,
          slug,
          message: lastError.message,
        }),
      );
    }
  }

  throw lastError ?? new Error(`LinkedIn profile lookup failed for ${slug}.`);
}

export async function GET(request: Request): Promise<Response> {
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

  try {
    const profile = await fetchProfile(slug);
    return NextResponse.json(profile, {
      headers: { "Cache-Control": "private, max-age=3600" },
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "LinkedIn profile lookup failed.";
    return NextResponse.json(
      { error: { code: "profile_unavailable", message } },
      { status: 502 },
    );
  }
}
