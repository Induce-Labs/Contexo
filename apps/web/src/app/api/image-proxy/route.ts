import { NextResponse } from "next/server";

import { assertAllowedUrl, fetchPublic, type PublicResponse, underDomain } from "@/lib/server/public-fetch";
import { withSession } from "@/lib/server/require-session";

const MAX_BYTES = 8 * 1024 * 1024;

const isAllowedImageHost = underDomain("cdninstagram.com", "fbcdn.net", "instagram.com", "licdn.com");

function parseTarget(raw: string | null): URL | null {
  if (!raw) {
    return null;
  }
  try {
    const parsed = new URL(raw);
    assertAllowedUrl(parsed, isAllowedImageHost);
    return parsed;
  } catch {
    return null;
  }
}

export const GET = withSession(async (request) => {
  const target = parseTarget(new URL(request.url).searchParams.get("url"));
  if (!target) {
    return NextResponse.json(
      {
        error: {
          code: "invalid_url",
          message: "Only https Instagram or LinkedIn CDN image URLs can be proxied.",
        },
      },
      { status: 400 },
    );
  }

  let upstream: PublicResponse;
  try {
    upstream = await fetchPublic(target, {
      allowHost: isAllowedImageHost,
      maxBytes: MAX_BYTES,
      maxRedirects: 1,
      timeoutMs: 20_000,
      headers: {
        Accept: "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        Referer: "https://www.instagram.com/",
        "User-Agent":
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      },
    });
  } catch {
    return NextResponse.json(
      { error: { code: "upstream_fetch_failed", message: "Could not fetch that image." } },
      { status: 502 },
    );
  }

  if (upstream.status < 200 || upstream.status >= 300) {
    return NextResponse.json(
      {
        error: {
          code: "upstream_status",
          message: `Instagram image request failed with status ${upstream.status} for host ${target.hostname}.`,
        },
      },
      { status: 502 },
    );
  }

  const contentType = upstream.contentType.split(";")[0].trim().toLowerCase();
  // SVG can carry scripts, and this response is served from our own address.
  if (!contentType.startsWith("image/") || contentType.includes("svg")) {
    return NextResponse.json(
      {
        error: {
          code: "not_an_image",
          message: `Upstream did not return an image (content-type ${contentType || "missing"}).`,
        },
      },
      { status: 415 },
    );
  }

  if (upstream.truncated) {
    return NextResponse.json(
      { error: { code: "too_large", message: "Image is larger than 8 MB." } },
      { status: 413 },
    );
  }

  return new Response(new Uint8Array(upstream.body), {
    status: 200,
    headers: {
      "Content-Type": contentType,
      "Cache-Control": "private, max-age=3600",
      "X-Content-Type-Options": "nosniff",
    },
  });
});
