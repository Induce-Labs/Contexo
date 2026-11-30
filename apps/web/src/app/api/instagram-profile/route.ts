import { NextResponse } from "next/server";

const HANDLE = /^(?!.*\.\.)(?!\.)(?!.*\.$)[A-Za-z0-9._]{1,30}$/;
const RESERVED = new Set([
  "p",
  "reel",
  "reels",
  "stories",
  "explore",
  "accounts",
  "direct",
  "about",
  "legal",
  "developer",
  "directory",
  "web",
]);

function isInstagramHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return host === "instagram.com" || host.endsWith(".instagram.com");
}

function isAllowedPhotoHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return (
    host === "cdninstagram.com" ||
    host.endsWith(".cdninstagram.com") ||
    host === "fbcdn.net" ||
    host.endsWith(".fbcdn.net") ||
    isInstagramHost(host)
  );
}

function decodeEntities(value: string): string {
  return value
    .replace(/&amp;/g, "&")
    .replace(/&#0*38;/g, "&")
    .replace(/&quot;/g, '"');
}

function looksLikeProfilePic(url: string): boolean {
  const lower = url.toLowerCase();
  if (/instagram\.com\/static|\/rsrc\.php|\/logo/i.test(lower)) {
    return false;
  }
  if (/\/t51\.\d+-15\//i.test(lower)) {
    return false;
  }
  return /\/t51\.\d+-19\//i.test(lower) || /profile_pic/i.test(lower);
}

function unescapeIgUrl(raw: string): string {
  return decodeEntities(raw).replace(/\\u0026/g, "&").replace(/\\\//g, "/").replace(/\\u002F/gi, "/");
}

function firstAllowedHttps(raw: string): string | null {
  const decoded = decodeEntities(raw).trim();
  if (!decoded || decoded.length > 4000) {
    return null;
  }
  let parsed: URL;
  try {
    parsed = new URL(decoded);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || !isAllowedPhotoHost(parsed.hostname)) {
    return null;
  }
  return parsed.toString();
}

function profilePhoto(html: string): string | null {
  // Public profile JSON names the avatar explicitly. og:image is often a recent post.
  const jsonPic =
    html.match(/"profile_pic_url_hd"\s*:\s*"((?:\\.|[^"\\])*)"/) ||
    html.match(/"profile_pic_url"\s*:\s*"((?:\\.|[^"\\])*)"/);
  if (jsonPic?.[1]) {
    const fromJson = firstAllowedHttps(unescapeIgUrl(jsonPic[1]));
    if (fromJson && !/\/t51\.\d+-15\//i.test(fromJson)) {
      return fromJson;
    }
  }

  const cdnMatches = html.matchAll(
    /https:\/\/[^"'\\\s]+(?:cdninstagram\.com|fbcdn\.net)[^"'\\\s]*/gi,
  );
  for (const match of cdnMatches) {
    const url = firstAllowedHttps(unescapeIgUrl(match[0]));
    if (url && looksLikeProfilePic(url)) {
      return url;
    }
  }

  const ogMatch =
    html.match(/property="og:image" content="([^"]+)"/i) ||
    html.match(/content="([^"]+)" property="og:image"/i);
  if (ogMatch?.[1]) {
    const og = firstAllowedHttps(unescapeIgUrl(ogMatch[1]));
    if (og && looksLikeProfilePic(og)) {
      return og;
    }
  }

  return null;
}

async function fetchProfile(handle: string): Promise<{ username: string; photo: string | null }> {
  const pageUrl = `https://www.instagram.com/${handle}/`;
  let lastError: Error | null = null;

  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const response = await fetch(pageUrl, {
        redirect: "follow",
        headers: {
          Accept: "text/html",
          "Accept-Language": "en-US,en;q=0.9",
          "User-Agent":
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        },
      });
      let finalHost = "";
      try {
        finalHost = new URL(response.url).hostname;
      } catch {
        finalHost = "";
      }
      if (!isInstagramHost(finalHost)) {
        throw new Error(
          `Instagram profile ${handle} left instagram.com and ended on ${finalHost || "an unknown host"}.`,
        );
      }
      const html = await response.text();
      if (!response.ok) {
        throw new Error(
          `Instagram profile ${handle} failed with status ${response.status}: ${html.slice(0, 200)}`,
        );
      }
      return { username: `@${handle}`, photo: profilePhoto(html) };
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error));
      console.warn(
        JSON.stringify({
          event: "instagram_profile_failed",
          attempt,
          handle,
          message: lastError.message,
        }),
      );
    }
  }

  throw lastError ?? new Error(`Instagram profile lookup failed for ${handle}.`);
}

export async function GET(request: Request): Promise<Response> {
  const handle = new URL(request.url).searchParams.get("handle")?.trim() ?? "";
  if (!HANDLE.test(handle) || RESERVED.has(handle.toLowerCase())) {
    return NextResponse.json(
      {
        error: {
          code: "invalid_handle",
          message: "Instagram username must be 1-30 letters, numbers, periods, or underscores.",
        },
      },
      { status: 400 },
    );
  }

  try {
    const profile = await fetchProfile(handle);
    return NextResponse.json(profile, {
      headers: { "Cache-Control": "private, max-age=3600" },
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Instagram profile lookup failed.";
    return NextResponse.json(
      { error: { code: "profile_unavailable", message } },
      { status: 502 },
    );
  }
}
