import { NextResponse } from "next/server";

const MAX_BYTES = 8 * 1024 * 1024;

function isAllowedImageHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return (
    host === "cdninstagram.com" ||
    host.endsWith(".cdninstagram.com") ||
    host === "fbcdn.net" ||
    host.endsWith(".fbcdn.net") ||
    host === "instagram.com" ||
    host.endsWith(".instagram.com") ||
    host === "media.licdn.com" ||
    host.endsWith(".licdn.com")
  );
}

function parseTarget(raw: string | null): URL | null {
  if (!raw) {
    return null;
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || !isAllowedImageHost(parsed.hostname)) {
    return null;
  }
  return parsed;
}

export async function GET(request: Request): Promise<Response> {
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

  const fetchImage = (url: URL) =>
    fetch(url.toString(), {
      redirect: "manual",
      headers: {
        Accept: "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        Referer: "https://www.instagram.com/",
        "User-Agent":
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      },
    });

  let upstream: Response;
  try {
    upstream = await fetchImage(target);
    if (upstream.status >= 300 && upstream.status < 400) {
      const next = parseTarget(upstream.headers.get("location"));
      if (!next) {
        return NextResponse.json(
          {
            error: {
              code: "upstream_redirect",
              message: `Image host redirected away from an allowed CDN (${upstream.status}).`,
            },
          },
          { status: 502 },
        );
      }
      upstream = await fetchImage(next);
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "Upstream fetch failed";
    return NextResponse.json(
      {
        error: {
          code: "upstream_fetch_failed",
          message: `Could not fetch image from ${target.hostname}: ${message}`,
        },
      },
      { status: 502 },
    );
  }

  if (!upstream.ok || !upstream.body) {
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

  const contentType = upstream.headers.get("content-type") || "";
  if (!contentType.toLowerCase().startsWith("image/")) {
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

  const reader = upstream.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      if (!value) {
        continue;
      }
      total += value.byteLength;
      if (total > MAX_BYTES) {
        await reader.cancel();
        return NextResponse.json(
          { error: { code: "too_large", message: "Image is larger than 8 MB." } },
          { status: 413 },
        );
      }
      chunks.push(value);
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed while reading image bytes";
    return NextResponse.json(
      { error: { code: "upstream_read_failed", message } },
      { status: 502 },
    );
  }

  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }

  return new Response(body, {
    status: 200,
    headers: {
      "Content-Type": contentType.split(";")[0] || "image/jpeg",
      "Cache-Control": "private, max-age=3600",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
