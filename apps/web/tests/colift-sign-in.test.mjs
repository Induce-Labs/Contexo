// Run with: node --test tests/colift-sign-in.test.mjs  (Node 22.18 or later reads the TypeScript directly)
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { googleSignInError } from "../src/lib/auth/google-sign-in-error.ts";
import { approveMcpGrant } from "../src/lib/auth/mcp-grant.ts";

const APP = "https://claude.test/client.json";

function fakeApi(items, spaces = ["a", "b"]) {
  const posts = [];
  const get = async (path) => ({ items: path === "/spaces" ? spaces.map((id) => ({ id })) : items });
  return { posts, get, post: async (path, body) => { posts.push([path, body]); } };
}
const grant = (changes) => ({ client_id: APP, space_ids: [], all_spaces: false, revoked_at: null, ...changes });
const approval = ["/mcp-oauth-grants", { client_id: APP, all_spaces: true }];
const revocation = ["/mcp-oauth-grants/revoke", { client_id: APP }];

test("undoing a new app's approval revokes it", async () => {
  for (const items of [[], [grant({ client_id: "other", all_spaces: true })], [grant({ all_spaces: true, revoked_at: "2027-01-01" })]]) {
    const api = fakeApi(items);
    await (await approveMcpGrant(APP, api))();
    assert.deepEqual(api.posts, [approval, revocation]);
  }
});

test("a failed re-approval leaves an existing all-Collections grant connected", async () => {
  const api = fakeApi([grant({ all_spaces: true })]);
  await (await approveMcpGrant(APP, api))();
  assert.deepEqual(api.posts, [approval]);
});

test("a failed re-approval puts back the Collections the app had", async () => {
  const api = fakeApi([grant({ space_ids: ["a", "b"] })]);
  await (await approveMcpGrant(APP, api))();
  assert.deepEqual(api.posts, [approval, ["/mcp-oauth-grants", { client_id: APP, space_ids: ["a", "b"] }]]);
});

test("deleted Collections are left out of the restore", async () => {
  const api = fakeApi([grant({ space_ids: ["a", "gone"] })], ["a"]);
  await (await approveMcpGrant(APP, api))();
  assert.deepEqual(api.posts[1], ["/mcp-oauth-grants", { client_id: APP, space_ids: ["a"] }]);
  const emptied = fakeApi([grant({ space_ids: ["gone"] })], []);
  await (await approveMcpGrant(APP, emptied))();
  assert.deepEqual(emptied.posts, [approval, revocation]);
});

test("nothing is approved when the existing grant cannot be read", async () => {
  const api = { ...fakeApi([]), get: async () => { throw new Error("offline"); } };
  await assert.rejects(approveMcpGrant(APP, api));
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
