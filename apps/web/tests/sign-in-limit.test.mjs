// Run with: node --test tests/sign-in-limit.test.mjs
// Real Better Auth with an in-memory database. The managed service is replaced; no request leaves the machine.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

process.env.NODE_ENV = "production"; // Better Auth's own limiter and address rules differ elsewhere.
const src = new URL("../src/", import.meta.url);
const stub = (code) => ({ url: `data:text/javascript,${encodeURIComponent(code)}`, shortCircuit: true });
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "next/headers") return stub("export const headers = async () => globalThis.testHeaders;");
    if (specifier === "next/navigation") {
      return stub("export const redirect = (to) => { throw Object.assign(new Error('redirect'), { to }); };");
    }
    if (specifier === "@/lib/auth/server") return stub("export const auth = globalThis.testManaged;");
    if (specifier === "@/lib/auth/prototype-server") return stub("export const stagingAuthFromHeaders = async () => globalThis.testSelfHosted();");
    if (specifier.startsWith("@/")) return next(new URL(`${specifier.slice(2)}.ts`, src).href, context);
    return next(specifier, context);
  },
});

const right = "right-local-password";
const reply = (password) => (password === right
  ? { data: { user: { emailVerified: true } } } : { error: { message: "Invalid email or password" } });
let managedCalls = 0;
globalThis.testManaged = { signIn: { email: async ({ password }) => { managedCalls += 1; return reply(password); } } };
globalThis.testSelfHosted = () => null;

const { betterAuth } = await import("better-auth");
const { memoryAdapter } = await import("better-auth/adapters/memory");
const { AttemptCounter, clientAddress, LIMITS, limitManagedSignIn, signInAttempts, signInLimitHooks, TOO_MANY_ATTEMPTS } =
  await import("../src/lib/auth/sign-in-limit.ts");
const { prototypeOptions } = await import("../src/lib/auth/prototype-options.ts");
const { signInWithEmail } = await import("../src/app/auth/sign-in/actions.ts");

const from = (address, extra = {}) => new Headers({ "x-forwarded-for": address, ...extra });
const minutes = (n) => n * 60_000;

// ---- the counting rules ----

test("an address is stopped after five failures, for that account only, and let back in later", () => {
  const counter = new AttemptCounter();
  for (let i = 0; i < LIMITS.pair; i += 1) assert.equal(counter.begin("203.0.113.1", "a@x.test", 0), true);
  assert.equal(counter.begin("203.0.113.1", " A@X.test ", 0), false, "letter case and spaces do not make a new account");
  assert.equal(counter.begin("203.0.113.1", "b@x.test", 0), true);
  assert.equal(counter.begin("203.0.113.1", "a@x.test", minutes(16)), true);
});

test("failures elsewhere never lock the owner out, even in a large attack", () => {
  const counter = new AttemptCounter();
  let guesses = 0;
  for (let bot = 0; bot < 200; bot += 1) for (let i = 0; i < 10; i += 1) guesses += counter.begin(`bot-${bot}`, "owner@x.test", 0);
  assert.ok(guesses < 200 * LIMITS.pair / 2, `the attack got ${guesses} guesses`);
  for (let i = 0; i < LIMITS.pairUnderAttack; i += 1) assert.equal(counter.begin("home", "owner@x.test", 0), true);
});

test("one address cannot try many accounts", () => {
  const counter = new AttemptCounter();
  let allowed = 0;
  for (let i = 0; i < 100; i += 1) allowed += counter.begin("203.0.113.1", `user${i}@x.test`, 0);
  assert.equal(allowed, LIMITS.address);
});

test("a correct password clears earlier mistakes, and repeated correct sign-ins are never limited", () => {
  const counter = new AttemptCounter();
  for (let i = 0; i < 4; i += 1) counter.begin("home", "a@x.test");
  for (let i = 0; i < 200; i += 1) {
    assert.equal(counter.begin("home", "a@x.test"), true);
    counter.succeed("home", "a@x.test");
  }
});

test("signing in to one's own account does not reset guesses against another", () => {
  const counter = new AttemptCounter();
  let guesses = 0;
  for (let i = 0; i < 50; i += 1) {
    guesses += counter.begin("203.0.113.1", "victim@x.test");
    if (counter.begin("203.0.113.1", "attacker@x.test")) counter.succeed("203.0.113.1", "attacker@x.test");
  }
  assert.equal(guesses, LIMITS.pair);
});

test("memory stays bounded, and a flood of new accounts stays cheap", () => {
  const counter = new AttemptCounter();
  const started = performance.now();
  for (let i = 0; i < 40_000; i += 1) counter.begin(`address-${i}`, `user-${i}@x.test`);
  assert.equal(counter.size, 50_000);
  assert.ok(performance.now() - started < 2000);
});

test("filling the memory with junk does not reset the count for an attacked account", () => {
  const counter = new AttemptCounter();
  let guesses = 0;
  while (counter.begin(null, "victim@x.test", 0)) guesses += 1;
  for (let i = 0; i < 120_000; i += 1) counter.begin(null, `junk-${i}`, 0);
  assert.equal(guesses, LIMITS.accountOnly);
  assert.equal(counter.begin(null, "victim@x.test", 0), false);
  assert.ok(counter.size <= 50_000);
});

test("addresses come only from the trusted header", () => {
  assert.equal(clientAddress(from("203.0.113.9")), "203.0.113.9");
  assert.equal(clientAddress(from("203.0.113.9"), null), null);
  assert.equal(clientAddress(from("203.0.113.9", { "x-real-ip": "198.51.100.1" }), "x-real-ip"), "198.51.100.1");
  assert.equal(clientAddress(from("1.1.1.1, 203.0.113.9")), null, "a list could start with the visitor's own claim");
  assert.equal(clientAddress(from("not an address")), null);
  assert.equal(clientAddress(from("2001:db8:1:2:aaaa::1")), clientAddress(from("2001:db8:1:2:bbbb::9")), "one IPv6 network counts once");
});

// ---- self-hosted sign-in, through both ways in ----

async function selfHosted({ header } = {}) {
  const counter = new AttemptCounter();
  const baseURL = "https://notes.example.org";
  const tables = Object.fromEntries(["user", "session", "account", "verification", "jwks", "oauthClient", "oauthResource",
    "oauthClientResource", "oauthRefreshToken", "oauthAccessToken", "oauthConsent"].map((name) => [name, []]));
  const auth = betterAuth({
    ...prototypeOptions({ baseURL, database: memoryAdapter(tables), secret: "s".repeat(32),
      google: { clientId: "fixture", clientSecret: "fixture" } }),
    hooks: signInLimitHooks(header, counter),
    logger: { disabled: true },
  });
  const context = await auth.$context;
  const user = await context.adapter.create({ model: "user", data: { email: "a@x.test", emailVerified: true, name: "A", createdAt: new Date(), updatedAt: new Date() } });
  await context.internalAdapter.linkAccount({ userId: user.id, accountId: user.id, providerId: "credential", password: await context.password.hash(right) });
  const status = (error) => error.statusCode;
  return {
    auth,
    direct: (password, headers) => auth.api.signInEmail({ body: { email: "a@x.test", password }, headers }).then(() => 200, status),
    http: (password, headers) => auth.handler(new Request(`${baseURL}/api/auth-prototype/sign-in/email`, {
      method: "POST", headers: { origin: baseURL, "content-type": "application/json", ...Object.fromEntries(headers) },
      body: JSON.stringify({ email: "a@x.test", password }) })),
  };
}
const repeat = async (n, attempt) => { const all = []; for (let i = 0; i < n; i += 1) all.push(await attempt(i)); return all; };

test("the sign-in form's direct calls are limited, and a mistake or two is not punished", async () => {
  const { direct } = await selfHosted();
  const home = from("198.51.100.7");
  assert.deepEqual(await repeat(2, () => direct("wrong", home)), [401, 401]);
  assert.equal(await direct(right, home), 200);
  const bot = from("203.0.113.1");
  assert.deepEqual(await repeat(8, () => direct("wrong", bot)), [401, 401, 401, 401, 401, 429, 429, 429]);
  assert.equal(await direct(right, bot), 429, "a blocked address learns nothing from the right password");
  assert.equal(await direct(right, home), 200, "the owner is not affected");
});

test("parallel guesses cannot slip through together", async () => {
  const { direct } = await selfHosted();
  const results = await Promise.all(Array.from({ length: 20 }, () => direct("wrong", from("203.0.113.1"))));
  assert.equal(results.filter((status) => status === 401).length, LIMITS.pair);
});

test("the form and the HTTP endpoint share one limit", async () => {
  const { direct, http } = await selfHosted();
  const bot = from("203.0.113.1");
  assert.deepEqual(await repeat(5, () => direct("wrong", bot)), [401, 401, 401, 401, 401]);
  const refused = await http(right, bot);
  assert.equal(refused.status, 429);
  assert.equal(refused.headers.get("retry-after"), "900");
  assert.equal((await refused.json()).message, TOO_MANY_ATTEMPTS);
  assert.equal((await http(right, from("198.51.100.7"))).status, 200);
});

test("without a trusted header, made-up addresses do not buy more guesses", async () => {
  const { direct } = await selfHosted({ header: null });
  const results = await repeat(LIMITS.accountOnly + 5, (i) => direct("wrong", from(`203.0.113.${i}`)));
  assert.equal(results.filter((status) => status === 401).length, LIMITS.accountOnly);
});

// ---- the form itself, in each mode ----

const submit = async (email, password) => {
  const form = new FormData();
  form.set("email", email); form.set("password", password);
  try { return (await signInWithEmail(null, form)).error; } catch (error) { if (error.to) return `-> ${error.to}`; throw error; }
};

test("managed sign-in: the form stops before asking the service, and a good sign-in works", async () => {
  globalThis.testHeaders = from("198.51.100.20");
  assert.match(await submit("m@x.test", right), /^-> \/auth\/dashboard-signed-in/);
  globalThis.testHeaders = from("203.0.113.20");
  managedCalls = 0;
  const answers = await repeat(7, () => submit("m@x.test", "wrong"));
  assert.deepEqual(answers.slice(5), [TOO_MANY_ATTEMPTS, TOO_MANY_ATTEMPTS]);
  assert.equal(managedCalls, 5);
  globalThis.testHeaders = from("198.51.100.20");
  assert.match(await submit("m@x.test", right), /^-> /);
});

test("self-hosted sign-in: the form says when to come back", async () => {
  const { auth } = await selfHosted();
  globalThis.testSelfHosted = () => ({ prototype: auth, requestHeaders: from("203.0.113.30") });
  const answers = await repeat(6, () => submit("a@x.test", "wrong"));
  assert.match(answers[4], /Could not sign in/);
  assert.equal(answers[5], TOO_MANY_ATTEMPTS);
  globalThis.testSelfHosted = () => ({ prototype: auth, requestHeaders: from("198.51.100.30") });
  assert.match(await submit("a@x.test", right), /^-> /);
  globalThis.testSelfHosted = () => null;
});

test("managed sign-in: the HTTP route is limited, and other routes pass untouched", async () => {
  let calls = 0;
  const POST = limitManagedSignIn(async (request) => {
    calls += 1;
    const { password } = await request.json();
    return new Response(null, { status: password === right ? 200 : 401 });
  }, new AttemptCounter());
  const post = (path, password, address) => POST(new Request(`https://contexo.test/api/auth/${path}`, {
    method: "POST", headers: from(address), body: JSON.stringify({ email: "a@x.test", password }) }), {}).then(({ status }) => status);
  assert.deepEqual(await repeat(6, () => post("sign-in/email", "wrong", "203.0.113.1")), [401, 401, 401, 401, 401, 429]);
  assert.equal(await post("sign-in//email/", right, "203.0.113.1"), 429);
  assert.equal(calls, 5);
  assert.equal(await post("sign-in/email", right, "198.51.100.7"), 200);
  assert.deepEqual(await repeat(8, () => post("sign-out", "wrong", "203.0.113.1")), Array(8).fill(401));
});

test("managed sign-in: another spelling of the address or body does not get round the limit", async () => {
  const POST = limitManagedSignIn(async () => new Response(null, { status: 401 }), new AttemptCounter());
  // As Next.js calls it: the address as sent, and the route segments already decoded.
  const post = (url, segments, address, body = { email: "a@x.test", password: "wrong" }) => {
    const form = body instanceof URLSearchParams;
    return POST(new Request(`https://contexo.test/api/auth/${url}`, {
      method: "POST", body: form ? String(body) : JSON.stringify(body),
      headers: from(address, { "content-type": form ? "application/x-www-form-urlencoded" : "application/json" }),
    }), { params: Promise.resolve({ path: segments }) }).then(({ status }) => status);
  };
  const spellings = [
    ["sign-in/%65mail", ["sign-in", "email"]], ["sign%2Din/email", ["sign-in", "email"]], ["sign-in%2Femail", ["sign-in/email"]],
    ["sign-in/%2565mail", ["sign-in", "%65mail"]], ["sign-in/ema%09il", ["sign-in", "ema\til"]], ["sign-in/email%3Fx", ["sign-in", "email?x"]],
    ["sign-in/email%23", ["sign-in", "email#"]], ["sign-in%5Cemail", ["sign-in\\email"]], ["SIGN-IN/EMAIL", ["SIGN-IN", "EMAIL"]],
  ];
  for (let i = 0; i < 5; i += 1) await post("sign-in/email", ["sign-in", "email"], "203.0.113.1");
  for (const [url, segments] of spellings) assert.equal(await post(url, segments, "203.0.113.1"), 429, url);
  const asForm = () => new URLSearchParams({ email: "b@x.test", password: "wrong" });
  for (let i = 0; i < 5; i += 1) assert.equal(await post("sign-in/email", ["sign-in", "email"], "203.0.113.2", asForm()), 401);
  assert.equal(await post("sign-in/email", ["sign-in", "email"], "203.0.113.2", { email: "b@x.test", password: "wrong" }), 429,
    "a form-encoded body is counted against the same account");
});

test("every copy of the module shares one set of counts", async () => {
  const again = await import("../src/lib/auth/sign-in-limit.ts?second-copy");
  assert.equal(again.signInAttempts, signInAttempts);
});
