/**
 * Server-side fetching of addresses that users can influence.
 *
 * The connection itself resolves the name, checks every answer and connects to a checked address, so there is no
 * second DNS lookup that could return something else. Every redirect goes through the same checks.
 */
import { lookup as dnsLookup, type LookupAddress } from "node:dns";
import https from "node:https";
import { BlockList, isIP, type LookupFunction } from "node:net";

const blockedV4 = new BlockList();
for (const [network, prefix] of [
  ["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16],
  ["172.16.0.0", 12], ["192.0.0.0", 24], ["192.0.2.0", 24], ["192.88.99.0", 24], ["192.168.0.0", 16],
  ["198.18.0.0", 15], ["198.51.100.0", 24], ["203.0.113.0", 24], ["224.0.0.0", 3],
  ["168.63.129.16", 32], // Azure's host service: publicly numbered but internal to a virtual machine.
] as const) blockedV4.addSubnet(network, prefix, "ipv4");

// Only 2000::/3 is global unicast. That alone rejects loopback, link-local, unique-local, NAT64 and IPv4-mapped.
const globalV6 = new BlockList();
globalV6.addSubnet("2000::", 3, "ipv6");
const blockedV6 = new BlockList();
for (const [network, prefix] of [
  ["2001::", 23], ["2001:db8::", 32], ["2002::", 16], ["3fff::", 20],
] as const) blockedV6.addSubnet(network, prefix, "ipv6");

export function isPublicAddress(address: string): boolean {
  const family = isIP(address);
  if (family === 4) return !blockedV4.check(address, "ipv4");
  if (family === 6) return globalV6.check(address, "ipv6") && !blockedV6.check(address, "ipv6");
  return false;
}

/** The request was refused before connecting, as opposed to failing on the network. */
export class BlockedAddressError extends Error {}

type Resolver = (
  hostname: string,
  options: { all: true; verbatim: true },
  callback: (error: NodeJS.ErrnoException | null, addresses: LookupAddress[]) => void,
) => void;

/** A lookup for `net.connect` that fails unless every answer is public. */
export function publicOnlyLookup(resolve: Resolver = dnsLookup): LookupFunction {
  return (hostname, options, callback) => {
    resolve(hostname, { all: true, verbatim: true }, (error, addresses) => {
      if (error) return callback(error, "", 0);
      if (addresses.length === 0 || addresses.some(({ address }) => !isPublicAddress(address))) {
        return callback(new BlockedAddressError("The address is not public."), "", 0);
      }
      if (options.all) (callback as unknown as (e: null, a: LookupAddress[]) => void)(null, addresses);
      else callback(null, addresses[0].address, addresses[0].family);
    });
  };
}

/** https on the default port, no credentials, and a DNS name rather than an IP address. */
export function assertAllowedUrl(url: URL, allowHost: (hostname: string) => boolean = () => true): void {
  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  if (url.protocol !== "https:" || url.port !== "" || url.username || url.password) {
    throw new BlockedAddressError("Only plain https addresses are allowed.");
  }
  if (!host.includes(".") || isIP(host) || host.startsWith("[") || !allowHost(host)) {
    throw new BlockedAddressError("The host is not allowed.");
  }
}

export type PublicResponse = { status: number; contentType: string; body: Buffer; url: URL; truncated: boolean };

type Options = {
  headers?: Record<string, string>;
  /** Checked for the first address and for every redirect. */
  allowHost?: (hostname: string) => boolean;
  maxBytes: number;
  maxRedirects?: number;
  /** For the whole operation, redirects and body included. */
  timeoutMs?: number;
  /** Test seams. */
  lookup?: LookupFunction;
  request?: typeof https.get;
};

function requestOnce(url: URL, options: Options, signal: AbortSignal) {
  return new Promise<{ location?: string; response: PublicResponse }>((resolve, reject) => {
    const req = (options.request ?? https.get)(
      url,
      // No shared agent: a pooled socket would skip the lookup check.
      { agent: false, headers: { "Accept-Encoding": "identity", ...options.headers }, lookup: options.lookup ?? publicOnlyLookup(), signal },
      (res) => {
        const status = res.statusCode ?? 0;
        const location = res.headers.location;
        const chunks: Buffer[] = [];
        let size = 0;
        const finish = (truncated: boolean) =>
          resolve({ response: { status, contentType: res.headers["content-type"] ?? "", body: Buffer.concat(chunks), url, truncated } });
        res.on("error", reject);
        if (status >= 300 && status < 400 && location) {
          resolve({ location, response: { status, contentType: "", body: Buffer.alloc(0), url, truncated: false } });
          res.destroy();
          return;
        }
        res.on("data", (chunk: Buffer) => {
          if (size + chunk.length > options.maxBytes) {
            finish(true);
            res.destroy();
            return;
          }
          size += chunk.length;
          chunks.push(chunk);
        });
        res.on("end", () => finish(false));
      },
    );
    req.on("error", reject);
  });
}

/** The only caller headers that follow a redirect to another origin. Anything else may be meant for one site. */
function headersForAnotherOrigin(headers: Record<string, string> = {}): Record<string, string> {
  return Object.fromEntries(Object.entries(headers).filter(([name, value]) => {
    const key = name.toLowerCase();
    if (key === "accept" || key === "accept-language" || key === "user-agent") return true;
    // A referrer that names only a site carries no path or token.
    return key === "referer" && URL.canParse(value) && `${new URL(value).origin}/` === value;
  }));
}

export async function fetchPublic(start: URL, options: Options): Promise<PublicResponse> {
  const signal = AbortSignal.timeout(options.timeoutMs ?? 8000);
  let url = start;
  let headers = options.headers;
  for (let hop = 0; hop <= (options.maxRedirects ?? 3); hop += 1) {
    assertAllowedUrl(url, options.allowHost);
    const { location, response } = await requestOnce(url, { ...options, headers }, signal);
    if (!location) return response;
    const next = new URL(location, url);
    // Once dropped, a header stays dropped, even if a later redirect comes back.
    if (next.origin !== url.origin) headers = headersForAnotherOrigin(headers);
    url = next;
  }
  throw new Error("The site redirected too many times.");
}

/** True when `hostname` is one of `domains` or below it. */
export function underDomain(...domains: string[]): (hostname: string) => boolean {
  return (hostname) => {
    const host = hostname.toLowerCase();
    return domains.some((domain) => {
      const name = domain.toLowerCase();
      return host === name || host.endsWith(`.${name}`);
    });
  };
}
