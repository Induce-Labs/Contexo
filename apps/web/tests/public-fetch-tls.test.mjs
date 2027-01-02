// Run with: node --test tests/public-fetch-tls.test.mjs
// Real certificates, sockets and timeouts on this computer. Needs the openssl command, and is skipped without it.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import https from "node:https";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

import { BlockedAddressError, fetchPublic, publicOnlyLookup } from "../src/lib/server/public-fetch.ts";

let hasOpenssl = true;
try { execFileSync("openssl", ["version"], { stdio: "ignore" }); } catch { hasOpenssl = false; }
const skip = hasOpenssl ? false : "openssl is not installed";

let folder, ca, requests = 0;
const servers = {};
const pages = {
  "/ok": (_, response) => response.end("ok"),
  "/big": (_, response) => {
    response.on("error", () => {});
    const more = () => { while (!response.destroyed && response.write(Buffer.alloc(65536))); if (!response.destroyed) response.once("drain", more); };
    more();
  },
  "/drip": (_, response) => { const timer = setInterval(() => response.write("x"), 50); response.on("close", () => clearInterval(timer)); },
  "/silent": () => {},
  "/slow-loop": (_, response) => setTimeout(() => response.writeHead(302, { location: "/slow-loop" }).end(), 200),
  "/to-private": (_, response) => response.writeHead(302, { location: "https://inside.example/ok" }).end(),
};

before(async () => {
  if (skip) return;
  folder = mkdtempSync(join(tmpdir(), "contexo-tls-"));
  const at = (name) => join(folder, name);
  const openssl = (...args) => execFileSync("openssl", args, { cwd: folder, stdio: "ignore", env: { ...process.env, MSYS_NO_PATHCONV: "1" } });
  openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj", "/CN=Test CA");
  ca = readFileSync(at("ca.pem"));
  for (const name of ["good", "other"]) {
    writeFileSync(at(`${name}.ext`), `subjectAltName=DNS:${name}.example`);
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", `${name}.key`, "-out", `${name}.csr`, "-subj", `/CN=${name}.example`);
    openssl("x509", "-req", "-in", `${name}.csr`, "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", `${name}.pem`, "-days", "2", "-extfile", `${name}.ext`);
  }
  for (const name of ["good", "other"]) {
    servers[name] = https.createServer({ key: readFileSync(at(`${name}.key`)), cert: readFileSync(at(`${name}.pem`)) }, (request, response) => {
      requests += 1;
      pages[request.url](request, response);
    });
    await new Promise((ready) => servers[name].listen(0, "127.0.0.1", ready));
  }
});
after(() => {
  for (const server of Object.values(servers)) { server.closeAllConnections(); server.close(); }
  if (folder) rmSync(folder, { recursive: true, force: true });
});

const toLoopback = (_host, options, callback) => (options.all ? callback(null, [{ address: "127.0.0.1", family: 4 }]) : callback(null, "127.0.0.1", 4));
/** Only the port, the trusted test CA and (unless given) the DNS answer differ from real use. */
const get = (path, { server = "good", trust = true, ...options } = {}) =>
  fetchPublic(new URL(path, "https://good.example"), {
    maxBytes: 1000, lookup: toLoopback, ...options,
    request: (url, settings, callback) => https.get(url, { ...settings, port: servers[server].address().port, ...(trust ? { ca } : {}) }, callback),
  });

test("only a trusted certificate for the requested name is accepted", { skip }, async () => {
  assert.equal((await get("/ok")).body.toString(), "ok");
  await assert.rejects(get("/ok", { server: "other" }), { code: "ERR_TLS_CERT_ALTNAME_INVALID" });
  await assert.rejects(get("/ok", { trust: false }), /certificate/);
});

test("a rebinding name and a redirect to a private name never reach the local server", { skip }, async () => {
  let answers = 0;
  const checked = publicOnlyLookup((_host, _options, callback) => {
    answers += 1;
    callback(null, [{ address: answers % 2 ? "127.0.0.1" : "93.184.215.14", family: 4 }]);
  });
  requests = 0;
  await assert.rejects(get("/ok", { lookup: checked }), BlockedAddressError);
  assert.equal(requests, 0);
  answers = 0;
  const lookup = (host, options, callback) => (host === "good.example" ? toLoopback : checked)(host, options, callback);
  await assert.rejects(get("/to-private", { lookup }), BlockedAddressError);
  assert.equal(requests, 1);
});

test("one time limit covers silence, slow bodies, redirects and DNS", { skip }, async () => {
  for (const [path, options] of [["/silent"], ["/drip"], ["/slow-loop", { maxRedirects: 100 }], ["/ok", { lookup: () => {} }]]) {
    const started = performance.now();
    await assert.rejects(get(path, { timeoutMs: 500, ...options }), path);
    assert.ok(performance.now() - started < 2000, path);
  }
});

test("an endless body is cut off", { skip }, async () => {
  assert.equal((await get("/big")).truncated, true);
});
