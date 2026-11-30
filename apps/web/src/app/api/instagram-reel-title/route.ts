import { NextResponse } from "next/server";

const SHORTCODE = /^[A-Za-z0-9_-]{1,40}$/;
const MAX_TITLE = 180;

function cleanTitle(value: unknown): string | null {
  if (typeof value !== "string") {
    return null;
  }
  const text = value.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim();
  if (!text || /^(?:\(\d+\)\s*)?instagram$/i.test(text)) {
    return null;
  }
  return text.length > MAX_TITLE ? `${text.slice(0, MAX_TITLE - 3)}...` : text;
}

function isInstagramHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return host === "instagram.com" || host.endsWith(".instagram.com");
}

async function fetchOembedTitle(code: string): Promise<string> {
  const endpoint = `https://www.instagram.com/api/v1/oembed/?url=${encodeURIComponent(
    `https://www.instagram.com/reel/${code}/`,
  )}`;
  let lastError: Error | null = null;

  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const response = await fetch(endpoint, {
        redirect: "follow",
        headers: {
          Accept: "application/json",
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
      if (!isInstagramHost(finalHost)) {
        throw new Error(
          `Instagram oEmbed for reel ${code} left instagram.com and ended on ${finalHost || "an unknown host"}.`,
        );
      }
      const body = await response.text();
      if (!response.ok) {
        throw new Error(
          `Instagram oEmbed for reel ${code} failed with status ${response.status}: ${body.slice(0, 300)}`,
        );
      }
      let parsed: unknown;
      try {
        parsed = JSON.parse(body);
      } catch {
        throw new Error(`Instagram oEmbed for reel ${code} did not return JSON.`);
      }
      const title = cleanTitle(
        parsed && typeof parsed === "object" && "title" in parsed
          ? (parsed as { title?: unknown }).title
          : null,
      );
      if (!title) {
        throw new Error(`Instagram oEmbed for reel ${code} did not include a title.`);
      }
      return title;
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error));
      console.warn(
        JSON.stringify({
          event: "instagram_reel_title_failed",
          attempt,
          code,
          message: lastError.message,
        }),
      );
    }
  }

  throw lastError ?? new Error(`Instagram oEmbed for reel ${code} failed.`);
}

export async function GET(request: Request): Promise<Response> {
  const code = new URL(request.url).searchParams.get("code")?.trim() ?? "";
  if (!SHORTCODE.test(code)) {
    return NextResponse.json(
      {
        error: {
          code: "invalid_shortcode",
          message: "Reel shortcode must be 1-40 letters, numbers, underscores, or hyphens.",
        },
      },
      { status: 400 },
    );
  }

  try {
    const title = await fetchOembedTitle(code);
    return NextResponse.json(
      { title },
      { headers: { "Cache-Control": "private, max-age=3600" } },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "Instagram reel title lookup failed.";
    return NextResponse.json(
      { error: { code: "reel_title_unavailable", message } },
      { status: 502 },
    );
  }
}
