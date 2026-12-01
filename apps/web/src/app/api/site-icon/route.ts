import { lookup } from "node:dns/promises";

import { NextResponse } from "next/server";

const HOSTNAME =
  /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/i;

const MAX_HTML_BYTES = 256 * 1024;
const MAX_REDIRECTS = 3;

function jsonError(status: number, code: string, message: string): Response {
  return NextResponse.json({ error: { code, message } }, { status });
}

function isPublicAddress(address: string): boolean {
  const mapped = address.toLowerCase().startsWith("::ffff:") ? address.slice(7) : address;
  if (mapped.includes(":")) {
    const lower = mapped.toLowerCase();
    if (lower === "::1" || lower === "::") {
      return false;
    }
    if (lower.startsWith("fc") || lower.startsWith("fd")) {
      return false;
    }
    // fe80::/10 link-local covers fe80–febf.
    if (/^fe[89ab]/i.test(lower)) {
      return false;
    }
    if (lower.startsWith("2001:db8")) {
      return false;
    }
    return true;
  }
  const parts = mapped.split(".").map((part) => Number(part));
  if (parts.length !== 4 || parts.some((part) => !Number.isInteger(part) || part < 0 || part > 255)) {
    return false;
  }
  const [a, b] = parts;
  if (a === 10 || a === 127 || a === 0) return false;
  if (a === 169 && b === 254) return false;
  if (a === 172 && b >= 16 && b <= 31) return false;
  if (a === 192 && b === 168) return false;
  if (a === 100 && b >= 64 && b <= 127) return false;
  if (a === 192 && b === 0 && (parts[2] === 0 || parts[2] === 2)) return false;
  if (a === 198 && (b === 18 || b === 19 || b === 51)) return false;
  if (a >= 224) return false;
  return true;
}

async function assertPublicHost(hostname: string): Promise<void> {
  if (!HOSTNAME.test(hostname) || hostname.includes("..")) {
    throw new Error(`Hostname "${hostname}" is not a public website.`);
  }
  let records: { address: string }[];
  try {
    records = await lookup(hostname, { all: true, verbatim: true });
  } catch (error) {
    const message = error instanceof Error ? error.message : "DNS lookup failed";
    throw new Error(`Could not resolve ${hostname}: ${message}`);
  }
  if (records.length === 0) {
    throw new Error(`Could not resolve ${hostname}: no addresses.`);
  }
  const blocked = records.find((record) => !isPublicAddress(record.address));
  if (blocked) {
    throw new Error(`Hostname "${hostname}" does not resolve to a public address.`);
  }
}

function attr(tag: string, name: string): string | null {
  const match = tag.match(new RegExp(`\\b${name}\\s*=\\s*("([^"]*)"|'([^']*)')`, "i"));
  return match?.[2] ?? match?.[3] ?? null;
}

function bestIconUrl(html: string, base: URL): URL | null {
  const tags = html.match(/<link\b[^>]*>/gi) ?? [];
  let best: { url: URL; score: number } | null = null;
  for (const tag of tags) {
    const rel = (attr(tag, "rel") || "").toLowerCase();
    if (rel.includes("mask-icon")) {
      continue;
    }
    const tokens = rel.split(/\s+/);
    const isIcon =
      tokens.includes("icon") ||
      tokens.includes("apple-touch-icon") ||
      tokens.includes("apple-touch-icon-precomposed") ||
      tokens.includes("fluid-icon");
    if (!isIcon) {
      continue;
    }
    const href = attr(tag, "href")?.trim();
    if (!href) {
      continue;
    }
    let icon: URL;
    try {
      icon = new URL(href, base);
    } catch {
      continue;
    }
    if (icon.protocol !== "https:") {
      continue;
    }
    const type = (attr(tag, "type") || "").toLowerCase();
    const sizes = attr(tag, "sizes") || "";
    const parsed = sizes
      .split(/\s+/)
      .map((part) => Number.parseInt(part, 10))
      .filter((size) => Number.isFinite(size) && size > 0);
    const size = parsed.length > 0 ? Math.max(...parsed) : 0;
    let score = size;
    if (type.includes("svg") || icon.pathname.toLowerCase().endsWith(".svg")) {
      score += 1000;
    }
    if (rel.includes("apple-touch-icon")) {
      score += 180;
    }
    if (rel.includes("fluid-icon")) {
      score += 400;
    }
    if (!best || score > best.score) {
      best = { url: icon, score };
    }
  }
  return best?.url ?? null;
}

async function readLimited(response: Response, maxBytes: number, hostname: string): Promise<string> {
  if (!response.body) {
    throw new Error(`Homepage for ${hostname} returned an empty body.`);
  }
  const reader = response.body.getReader();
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
      if (total > maxBytes) {
        await reader.cancel();
        break;
      }
      chunks.push(value);
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed while reading homepage";
    throw new Error(`Could not read homepage for ${hostname}: ${message}`);
  }
  const body = new Uint8Array(chunks.reduce((sum, chunk) => sum + chunk.byteLength, 0));
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(body);
}

async function fetchHomepage(start: URL): Promise<{ html: string; finalUrl: URL }> {
  let current = start;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop += 1) {
    await assertPublicHost(current.hostname);
    let response: Response;
    try {
      response = await fetch(current, {
        redirect: "manual",
        signal: AbortSignal.timeout(6000),
        headers: {
          Accept: "text/html",
          "User-Agent": "ContexoSiteIcon/1.0",
        },
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : "request failed";
      throw new Error(`Could not fetch https://${current.hostname}/: ${message}`);
    }
    if (response.status >= 300 && response.status < 400) {
      const location = response.headers.get("location");
      if (!location) {
        throw new Error(`Homepage for ${current.hostname} redirected without a Location header (${response.status}).`);
      }
      const next = new URL(location, current);
      if (next.protocol !== "https:") {
        throw new Error(`Homepage for ${current.hostname} redirected to a non-https URL.`);
      }
      current = next;
      continue;
    }
    if (!response.ok) {
      throw new Error(`Homepage for ${current.hostname} returned status ${response.status}.`);
    }
    const html = await readLimited(response, MAX_HTML_BYTES, current.hostname);
    return { html, finalUrl: current };
  }
  throw new Error(`Homepage for ${start.hostname} redirected more than ${MAX_REDIRECTS} times.`);
}

export async function GET(request: Request): Promise<Response> {
  const domain = new URL(request.url).searchParams.get("domain")?.trim().toLowerCase().replace(/\.$/, "") ?? "";
  if (!domain || !HOSTNAME.test(domain)) {
    return jsonError(400, "invalid_domain", "Query param domain must be a public hostname like github.com.");
  }

  let homepage: { html: string; finalUrl: URL };
  try {
    homepage = await fetchHomepage(new URL(`https://${domain}/`));
  } catch (error) {
    const message = error instanceof Error ? error.message : "Homepage fetch failed";
    const status = message.includes("not a public") || message.includes("does not resolve to a public") ? 400 : 502;
    return jsonError(status, "icon_lookup_failed", message);
  }

  const icon = bestIconUrl(homepage.html, homepage.finalUrl);
  if (!icon) {
    return jsonError(
      404,
      "icon_not_found",
      `No favicon link was found on https://${homepage.finalUrl.hostname}/.`,
    );
  }

  try {
    await assertPublicHost(icon.hostname);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Icon host was rejected";
    return jsonError(400, "icon_host_rejected", message);
  }

  return NextResponse.redirect(icon, {
    status: 307,
    headers: { "Cache-Control": "public, max-age=86400" },
  });
}
