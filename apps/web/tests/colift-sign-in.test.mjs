// Run with: node --test tests/colift-sign-in.test.mjs  (Node 22.18 or later reads the TypeScript directly)
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { googleSignInError } from "../src/lib/auth/google-sign-in-error.ts";
import { prototypeOptions } from "../src/lib/auth/prototype-options.ts";
import { consentWithGrant, GrantNotRevokedError, prepareMcpGrant } from "../src/lib/auth/mcp-grant.ts";

const APP = "https://claude.test/client.json";

// Like the API: the list is capped at 100 unless one app is asked for.
function fakeApi(items) {
  const posts = [];
  const get = async (path) => {
    const id = new URL(path, "https://api.test").searchParams.get("client_id");
    return { items: (id ? items.filter((item) => item.client_id === id) : items).slice(0, 100) };
  };
  return { posts, get, post: async (path, body) => { posts.push([path, body]); } };
}
const grant = (changes) => ({ client_id: APP, space_ids: [], all_spaces: false, revoked_at: null, ...changes });
const approval = ["/mcp-oauth-grants", { client_id: APP, all_spaces: true }];
const revocation = ["/mcp-oauth-grants/revoke", { client_id: APP }];
const reply = (body, ok = true) => async () => ({ ok, json: async () => body });
const refused = reply({}, false);
const offline = async () => { throw new Error("offline"); };

async function run(items, send) {
  const api = fakeApi(items);
  const prepared = await prepareMcpGrant(APP, api);
  const before = [...api.posts];
  const outcome = await consentWithGrant(prepared, send).then((destination) => ({ destination }), (error) => ({ error }));
  return { api, before, ...outcome };
}

test("a new app is approved before consent and revoked when consent is refused or unanswered", async () => {
  for (const send of [refused, offline]) {
    for (const items of [[], [grant({ client_id: "other" })], [grant({ revoked_at: "2027-01-01" })]]) {
      const { api, before, error } = await run(items, send);
      assert.ok(error);
      assert.deepEqual(before, [approval]);
      assert.deepEqual(api.posts, [approval, revocation]);
    }
  }
});

test("an existing grant is untouched when consent is refused or unanswered, whatever it lists", async () => {
  for (const send of [refused, offline]) {
    for (const existing of [grant({ all_spaces: true }), grant({ space_ids: ["a"] }), grant({ space_ids: ["deleted"] }), grant({ space_ids: [] })]) {
      const { api, error } = await run([existing], send);
      assert.ok(error);
      assert.deepEqual(api.posts, []);
    }
  }
});

test("an existing grant changes only after consent is recorded", async () => {
  const { api, before, destination } = await run([grant({ space_ids: ["a"] })], reply({ url: "https://app.test/cb" }));
  assert.deepEqual(before, []);
  assert.deepEqual(api.posts, [approval]);
  assert.equal(destination, "https://app.test/cb");
});

test("a recorded consent with no usable address keeps the grant", async () => {
  for (const send of [reply({}), reply(null), async () => ({ ok: true, json: async () => { throw new Error("not JSON"); } })]) {
    for (const items of [[], [grant({ space_ids: ["a"] })]]) {
      const { api, destination, error } = await run(items, send);
      assert.equal(error, undefined);
      assert.equal(destination, undefined);
      assert.deepEqual(api.posts, [approval]);
    }
  }
});

test("an existing grant is found behind more than 100 newer ones", async () => {
  const others = Array.from({ length: 150 }, (_, n) => grant({ client_id: `other-${n}` }));
  const { api } = await run([...others, grant({ space_ids: ["a"] })], refused);
  assert.deepEqual(api.posts, []);
});

test("a grant that cannot be revoked after a refusal is reported", async () => {
  const api = fakeApi([]);
  const prepared = await prepareMcpGrant(APP, api);
  api.post = offline;
  await assert.rejects(consentWithGrant(prepared, refused), GrantNotRevokedError);
});

test("nothing is approved when the existing grant cannot be read", async () => {
  const api = { ...fakeApi([]), get: offline };
  await assert.rejects(prepareMcpGrant(APP, api));
  assert.deepEqual(api.posts, []);
});

test("Google errors name the product the person came from", () => {
  for (const code of ["account_not_linked", "state_mismatch", "unknown", null]) {
    assert.doesNotMatch(googleSignInError(code, "coLift"), /Contexo|MCP/);
  }
  assert.match(googleSignInError("account_not_linked", "coLift"), /your coLift account/);
  assert.match(googleSignInError("account_not_linked", "Contexo"), /your Contexo account/);
});

const script = fileURLToPath(new URL("../scripts/register-colift-client.mjs", import.meta.url));

function register(redirectUri, { secretExists = false, sqlExists = false, sqlName = "client.sql" } = {}) {
  const dir = mkdtempSync(join(tmpdir(), "colift-client-"));
  const secret = join(dir, "secret");
  const sql = join(dir, sqlName);
  if (secretExists) writeFileSync(secret, "keep");
  if (sqlExists) writeFileSync(sql, "keep");
  const run = spawnSync(process.execPath, [script, "https://api.test/api/v1", redirectUri, secret, sql]);
  const read = (path) => (existsSync(path) ? readFileSync(path, "utf8") : null);
  const result = { status: run.status, secret: read(secret), sql: read(sql) };
  rmSync(dir, { recursive: true, force: true });
  return result;
}

test("http is registered as native only on this computer", () => {
  for (const host of ["localhost", "127.0.0.1", "[::1]"]) {
    const result = register(`http://${host}:4173/api/contexo/callback`);
    assert.equal(result.status, 0);
    assert.match(result.sql, /'native'/);
  }
  assert.match(register("https://colift.test/api/contexo/callback").sql, /'web'/);
});

test("other http and non-web redirects are refused and write nothing", () => {
  for (const uri of ["http://colift.test/cb", "http://localhost.colift.test/cb", "http://127.0.0.1.nip.io/cb", "ftp://localhost/cb"]) {
    const result = register(uri);
    assert.notEqual(result.status, 0, uri);
    assert.deepEqual([result.secret, result.sql], [null, null], uri);
  }
});

test("an output that cannot be written leaves no secret behind", () => {
  const url = "https://colift.test/cb";
  assert.deepEqual(register(url, { sqlExists: true }), { status: 1, secret: null, sql: "keep" });
  assert.deepEqual(register(url, { secretExists: true }), { status: 1, secret: "keep", sql: null });
  assert.deepEqual(register(url, { sqlName: join("missing-folder", "client.sql") }), { status: 1, secret: null, sql: null });
});

test("only the REST API's access tokens are shortened to ten minutes", () => {
  const plugin = (options) => options.plugins.find((entry) => entry.id === "oauth-provider").options.resources;
  const base = { database: {}, secret: "s".repeat(32), google: { clientId: "x", clientSecret: "x" } };
  assert.deepEqual(plugin(prototypeOptions({ ...base, resource: "https://m.test/mcp", restResource: "https://a.test/api/v1" })),
    ["https://m.test/mcp", { identifier: "https://a.test/api/v1", accessTokenTtl: 600 }]);
  assert.deepEqual(plugin(prototypeOptions({ ...base, resource: "https://m.test/mcp" })), ["https://m.test/mcp"]);
});
