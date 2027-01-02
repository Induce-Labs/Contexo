// Run with: node --test tests/preview-routes.test.mjs
// Loads the real route handlers with the sign-in library and the network replaced. No request leaves the machine.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import https from "node:https";
import { registerHooks } from "node:module";
import { PassThrough } from "node:stream";
import { afterEach, test } from "node:test";

process.env.NEXT_PUBLIC_CONTEXO_AUTH_PROTOTYPE = "1"; // Self-hosted when testSelfHosted answers, otherwise managed.
const src = new URL("../src/", import.meta.url);
const stub = (code) => ({ url: `data:text/javascript,${encodeURIComponent(code)}`, shortCircuit: true });
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "@/lib/auth/server") {
      return stub("export const auth = { getSession: () => globalThis.testSession() };");
    }
    if (specifier === "@/lib/auth/prototype-server") {
      return stub("export const getStagingAuthPrototype = (request) => globalThis.testSelfHosted(request);");
    }
    if (specifier === "next/server") return next("next/server.js", context);
    if (specifier.startsWith("@/")) return next(new URL(`${specifier.slice(2)}.ts`, src).href, context);
    return next(specifier, context);
  },
});

const { assertAllowedUrl, BlockedAddressError, fetchPublic, isPublicAddress, publicOnlyLookup } =
  await import("../src/lib/server/public-fetch.ts");

const accounts = { "session=alice": "alice", "session=bob": "bob" };
let currentCookie = "";
globalThis.testSession = async () => ({ data: accounts[currentCookie] ? { session: { userId: accounts[currentCookie] } } : null });
globalThis.testSelfHosted = () => null;

const realGet = https.get;
let requested = [];
/** Answer https requests from a list of [url, status, headers, body]. */
function serve(pages) {
  requested = [];
  https.get = (url, options, callback) => {
    requested.push({ url: url.href, options });
    const page = pages[url.href];
    const request = new PassThrough();
    queueMicrotask(() => {
      if (!page) return request.emit("error", new Error("unexpected request"));
      const response = new PassThrough();
      Object.assign(response, { statusCode: page[0], headers: page[1] });
      callback(response);
      response.end(page[2] ?? "");
    });
    return request;
  };
}
afterEach(() => { https.get = realGet; });

const routes = {
  "site-icon": "domain=example.com",
  "image-proxy": `url=${encodeURIComponent("https://scontent.cdninstagram.com/a.jpg")}`,
  "x-profile": "handle=someone",
  "instagram-profile": "handle=someone",
  "instagram-reel-title": "code=abc",
  "linkedin-profile": "slug=someone",
};
async function call(name, query, cookie) {
  const { GET } = await import(`../src/app/api/${name}/route.ts`);
  currentCookie = cookie ?? "";
  return GET(new Request(`https://contexo.test/api/${name}?${query}`, { headers: cookie ? { cookie } : {} }));
}

// ---- addresses ----

test("private, internal and reserved addresses are not public", () => {
  for (const address of [
    "127.0.0.1", "127.8.8.8", "0.0.0.0", "10.0.0.1", "172.16.0.1", "172.31.255.255", "192.168.1.1", "100.64.0.1",
    "169.254.169.254", "169.254.170.2", "100.100.100.200", "168.63.129.16", "192.0.0.192", "198.18.0.1",
    "203.0.113.5", "224.0.0.1", "255.255.255.255",
    "::", "::1", "fe80::1", "fc00::1", "fd00:ec2::254", "fd12::1", "ff02::1", "2001:db8::1", "2002:7f00:1::",
    "::ffff:127.0.0.1", "::ffff:7f00:1", "::ffff:169.254.169.254", "::127.0.0.1", "64:ff9b::7f00:1", "2001::1",
    "not-an-address", "",
  ]) assert.equal(isPublicAddress(address), false, address);
});

test("ordinary internet addresses are public", () => {
  for (const address of ["8.8.8.8", "172.32.0.1", "198.51.1.1", "100.128.0.1", "2606:4700::1111", "2a00:1450::1"]) {
    assert.equal(isPublicAddress(address), true, address);
  }
});

test("only plain https addresses with a DNS name are allowed", () => {
  for (const url of [
    "http://example.com/", "ftp://example.com/", "file:///etc/passwd", "gopher://example.com/", "data:text/html,x",
    "https://example.com:8443/", "https://example.com:6379/", "https://user:pw@example.com/",
    "https://localhost/", "https://localhost./", "https://127.0.0.1/", "https://2130706433/", "https://0x7f.1/",
    "https://0177.0.0.1/", "https://[::1]/", "https://[::ffff:169.254.169.254]/", "https://169.254.169.254/latest/meta-data/",
  ]) assert.throws(() => assertAllowedUrl(new URL(url)), BlockedAddressError, url);
  assert.doesNotThrow(() => assertAllowedUrl(new URL("https://example.com/")));
});

// ---- DNS ----

const resolver = (...answers) => {
  const calls = [];
  const resolve = (host, _options, callback) => {
    calls.push(host);
    callback(null, answers[Math.min(calls.length, answers.length) - 1].map((address) => ({ address, family: address.includes(":") ? 6 : 4 })));
  };
  return { calls, resolve };
};
const lookupOnce = (resolve, options = {}) =>
  new Promise((done) => publicOnlyLookup(resolve)("name.test", options, (error, address, family) => done({ error, address, family })));

test("a name with any private answer is refused", async () => {
  for (const answers of [["127.0.0.1"], ["8.8.8.8", "10.0.0.1"], ["2606:4700::1111", "::1"], []]) {
    const { error } = await lookupOnce(resolver(answers).resolve);
    assert.ok(error instanceof BlockedAddressError, String(answers));
  }
});

test("the connection uses the checked answer, not a second lookup", async () => {
  const dns = resolver(["8.8.8.8"], ["127.0.0.1"]);
  assert.equal((await lookupOnce(dns.resolve)).address, "8.8.8.8");
  assert.equal(dns.calls.length, 1);
  assert.deepEqual((await lookupOnce(resolver(["8.8.8.8"]).resolve, { all: true })).address, [{ address: "8.8.8.8", family: 4 }]);
});

test("a real https request to a name that resolves privately stops before connecting", async () => {
  for (const address of ["127.0.0.1", "169.254.169.254", "::1"]) {
    await assert.rejects(
      fetchPublic(new URL("https://rebind.example/"), { maxBytes: 10, lookup: publicOnlyLookup(resolver([address]).resolve) }),
      BlockedAddressError, address);
  }
});

// ---- redirects and limits ----

test("redirects to private, internal or non-https addresses are refused without being requested", async () => {
  for (const location of [
    "http://example.com/", "https://127.0.0.1/", "https://localhost/", "https://169.254.169.254/latest/meta-data/",
    "https://[::1]/", "https://metadata/", "https://example.com:8080/", "file:///etc/passwd", "//10.0.0.1/",
  ]) {
    serve({ "https://start.example/": [302, { location }] });
    await assert.rejects(fetchPublic(new URL("https://start.example/"), { maxBytes: 10 }), BlockedAddressError, location);
    assert.equal(requested.length, 1, location);
  }
});

test("every request, including after a redirect, carries the checking lookup and no shared connection", async () => {
  serve({ "https://start.example/": [302, { location: "https://next.example/" }], "https://next.example/": [200, {}, "ok"] });
  const response = await fetchPublic(new URL("https://start.example/"), { maxBytes: 10 });
  assert.equal(response.body.toString(), "ok");
  assert.equal(requested.length, 2);
  for (const { options } of requested) {
    assert.equal(typeof options.lookup, "function");
    assert.equal(options.agent, false);
  }
});

test("redirect loops, disallowed hosts and long bodies are stopped", async () => {
  serve({ "https://loop.example/": [302, { location: "/" }] });
  await assert.rejects(fetchPublic(new URL("https://loop.example/"), { maxBytes: 10 }), /too many times/);
  serve({ "https://a.allowed.example/": [302, { location: "https://allowed.example.evil.test/" }] });
  const allowHost = (host) => host.endsWith("allowed.example");
  await assert.rejects(fetchPublic(new URL("https://a.allowed.example/"), { maxBytes: 10, allowHost }), BlockedAddressError);
  serve({ "https://big.example/": [200, {}, "x".repeat(50)] });
  assert.equal((await fetchPublic(new URL("https://big.example/"), { maxBytes: 10 })).truncated, true);
});

// ---- sign-in ----

test("every preview route refuses visitors and expired sessions before any request is made", async () => {
  for (const [name, query] of Object.entries(routes)) {
    for (const cookie of [undefined, "session=expired"]) {
      serve({});
      const response = await call(name, query, cookie);
      assert.equal(response.status, 401, name);
      assert.equal(requested.length, 0, name);
    }
  }
});

test("a session check that fails counts as signed out", async () => {
  const before = globalThis.testSession;
  globalThis.testSession = async () => { throw new Error("auth server down"); };
  assert.equal((await call("x-profile", routes["x-profile"], "session=broken")).status, 401);
  globalThis.testSession = before;
});

test("self-hosted sign-in needs a verified email", async () => {
  const users = { "session=new": { emailVerified: false }, "session=ok": { emailVerified: true } };
  globalThis.testSelfHosted = () => ({ api: { getSession: async ({ headers }) => ({ user: users[headers.get("cookie")] }) } });
  serve({ "https://example.com/": [404, {}] });
  assert.equal((await call("site-icon", routes["site-icon"], "session=new")).status, 401);
  assert.equal((await call("site-icon", routes["site-icon"], "session=ok")).status, 502);
  globalThis.testSelfHosted = () => null;
});

test("two accounts get the same public answer, one account's session never admits another visitor", async () => {
  serve({ "https://example.com/": [200, {}, '<link rel="icon" href="/icon.svg">'] });
  for (const cookie of ["session=alice", "session=bob"]) {
    const response = await call("site-icon", routes["site-icon"], cookie);
    assert.equal(response.status, 307);
    assert.equal(response.headers.get("location"), "https://example.com/icon.svg");
    assert.match(response.headers.get("cache-control"), /^private/);
  }
  assert.equal((await call("site-icon", routes["site-icon"])).status, 401);
  assert.equal((await call("site-icon", routes["site-icon"], "session=mallory")).status, 401);
  for (const { options } of requested) {
    assert.deepEqual(Object.keys(options.headers).filter((key) => /cookie|authorization/i.test(key)), []);
  }
});

test("every non-auth route under app/api is wrapped by the sign-in check", () => {
  const names = readdirSync(new URL("app/api/", src)).filter((name) => !name.startsWith("auth"));
  assert.deepEqual(names.sort(), Object.keys(routes).sort());
  for (const name of names) {
    const code = readFileSync(new URL(`app/api/${name}/route.ts`, src), "utf8");
    assert.match(code, /export const GET = withSession\(/, name);
    assert.doesNotMatch(code, /[^\w.]fetch\(|https\.get|export (const|async function|function) (POST|PUT|PATCH|DELETE)/, name);
  }
});

// ---- route behaviour ----

test("the site icon route gives the same answer for blocked and unreachable hosts", async () => {
  serve({ "https://blocked.example/": [302, { location: "https://127.0.0.1/" }] });
  const blocked = await (await call("site-icon", "domain=blocked.example", "session=alice")).text();
  const missing = await (await call("site-icon", "domain=missing.example", "session=alice")).text();
  assert.equal(blocked, missing);
});

test("the site icon route does not send the browser to an internal icon address", async () => {
  for (const href of ["https://127.0.0.1/i.png", "https://192.168.0.1/i.png", "https://localhost/i.png", "https://example.com:81/i.png"]) {
    serve({ "https://example.com/": [200, {}, `<link rel="icon" href="${href}">`] });
    assert.equal((await call("site-icon", routes["site-icon"], "session=alice")).status, 400, href);
  }
});

test("the image proxy serves CDN images but not other hosts, pages or SVG", async () => {
  const image = "https://scontent.cdninstagram.com/a.jpg";
  serve({ [image]: [200, { "content-type": "image/jpeg; x=1" }, "jpeg"] });
  const ok = await call("image-proxy", routes["image-proxy"], "session=alice");
  assert.equal(ok.status, 200);
  assert.equal(ok.headers.get("content-type"), "image/jpeg");
  assert.equal(await ok.text(), "jpeg");
  for (const type of ["image/svg+xml", "text/html"]) {
    serve({ [image]: [200, { "content-type": type }, "<svg/>"] });
    assert.equal((await call("image-proxy", routes["image-proxy"], "session=alice")).status, 415, type);
  }
  serve({});
  for (const url of ["https://evil.test/a.jpg", "https://cdninstagram.com.evil.test/a.jpg", "http://cdninstagram.com/a.jpg", "https://127.0.0.1/"]) {
    assert.equal((await call("image-proxy", `url=${encodeURIComponent(url)}`, "session=alice")).status, 400, url);
  }
  assert.equal(requested.length, 0);
});

test("profile routes return their public result to a signed-in person", async () => {
  serve({
    "https://api.fxtwitter.com/someone": [200, {}, JSON.stringify({ user: { avatar_url: "https://pbs.twimg.com/profile_images/1/a_normal.jpg" } })],
    "https://www.instagram.com/someone/": [200, {}, '"profile_pic_url":"https:\\/\\/x.cdninstagram.com\\/t51.2-19\\/a.jpg"'],
    "https://www.linkedin.com/in/someone/": [999, {}, "blocked"],
    [`https://www.instagram.com/api/v1/oembed/?url=${encodeURIComponent("https://www.instagram.com/reel/abc/")}`]: [200, {}, '{"title":"A reel"}'],
  });
  const answer = async (name) => (await call(name, routes[name], "session=alice")).json();
  assert.equal((await answer("x-profile")).photo, "https://pbs.twimg.com/profile_images/1/a_400x400.jpg");
  assert.equal((await answer("instagram-profile")).photo, "https://x.cdninstagram.com/t51.2-19/a.jpg");
  assert.equal((await answer("linkedin-profile")).photo, null);
  assert.equal((await answer("instagram-reel-title")).title, "A reel");
});
