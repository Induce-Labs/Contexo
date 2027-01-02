import { NextResponse } from "next/server";

import { bestIconUrl } from "@/lib/server/icon-link";
import { BlockedAddressError, fetchPublic } from "@/lib/server/public-fetch";
import { withSession } from "@/lib/server/require-session";

const HOSTNAME =
  /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/i;

const MAX_HTML_BYTES = 256 * 1024;
const MAX_ICON_BYTES = 1024 * 1024;
const ICO_SIGNATURE = Buffer.from([0, 0, 1, 0]);

function jsonError(status: number, code: string, message: string): Response {
  return NextResponse.json({ error: { code, message } }, { status });
}

async function fetchHomepage(start: URL): Promise<{ html: string; finalUrl: URL }> {
  const page = await fetchPublic(start, {
    maxBytes: MAX_HTML_BYTES,
    headers: { Accept: "text/html", "User-Agent": "ContexoSiteIcon/1.0" },
  });
  if (page.status < 200 || page.status >= 300) {
    throw new Error(`The site answered with status ${page.status}.`);
  }
  return { html: page.body.toString("utf8"), finalUrl: page.url };
}

export const GET = withSession(async (request) => {
  const domain = new URL(request.url).searchParams.get("domain")?.trim().toLowerCase().replace(/\.$/, "") ?? "";
  if (!domain || !HOSTNAME.test(domain)) {
    return jsonError(400, "invalid_domain", "Query param domain must be a public hostname like github.com.");
  }

  let homepage: { html: string; finalUrl: URL };
  try {
    homepage = await fetchHomepage(new URL(`https://${domain}/`));
  } catch (error) {
    // One answer for blocked, unresolved and unreachable hosts, so this cannot be used to map a network.
    console.warn(JSON.stringify({ event: "site_icon_failed", blocked: error instanceof BlockedAddressError }));
    return jsonError(502, "icon_lookup_failed", "Could not read that website.");
  }

  const icon = bestIconUrl(homepage.html, homepage.finalUrl);
  if (!icon) {
    return jsonError(
      404,
      "icon_not_found",
      `No favicon link was found on https://${homepage.finalUrl.hostname}/.`,
    );
  }

  // Served from here, never by redirect: a redirect would send the browser wherever the website chooses, and
  // the browser does not check for private addresses. fetchPublic checks every connection and every redirect.
  try {
    const image = await fetchPublic(icon, {
      maxBytes: MAX_ICON_BYTES,
      headers: { Accept: "image/*", "User-Agent": "ContexoSiteIcon/1.0" },
    });
    let contentType = image.contentType.split(";")[0].trim().toLowerCase();
    // Some servers send .ico files as plain bytes.
    if (!contentType.startsWith("image/") && image.body.subarray(0, 4).equals(ICO_SIGNATURE)) {
      contentType = "image/x-icon";
    }
    if (image.status < 200 || image.status >= 300 || !contentType.startsWith("image/") || image.truncated) {
      throw new Error("The icon address did not return a usable image.");
    }
    return new Response(new Uint8Array(image.body), {
      status: 200,
      headers: {
        "Content-Type": contentType,
        "Cache-Control": "private, max-age=86400",
        "X-Content-Type-Options": "nosniff",
        // An SVG opened directly must not run scripts on our address.
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
      },
    });
  } catch (error) {
    console.warn(JSON.stringify({ event: "site_icon_image_failed", blocked: error instanceof BlockedAddressError }));
    return jsonError(502, "icon_lookup_failed", "Could not read that website.");
  }
});
