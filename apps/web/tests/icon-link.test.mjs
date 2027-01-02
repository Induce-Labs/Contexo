// Run with: node --test tests/icon-link.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { bestIconUrl } from "../src/lib/server/icon-link.ts";

const base = new URL("https://site.example/");
const icon = (html) => bestIconUrl(html, base)?.href ?? null;

test("finds the icon a page names", () => {
  for (const [html, expected] of [
    ['<link rel="icon" href="/a.png">', "https://site.example/a.png"],
    ["<LINK REL='shortcut icon' HREF='//cdn.example/a.ico'>", "https://cdn.example/a.ico"],
    ['<link\n  rel = "icon"\n  href = "a.png"\n/>', "https://site.example/a.png"],
    ['<link rel="icon" sizes="16x16" href="/16.png"><link rel="icon" sizes="16x16 64x64" href="/64.png">', "https://site.example/64.png"],
    ['<link rel="icon" sizes="512x512" href="/big.png"><link rel="icon" href="/logo.svg">', "https://site.example/logo.svg"],
    ['<link rel="icon" sizes="32x32" href="/32.png"><link rel="apple-touch-icon" href="/touch.png">', "https://site.example/touch.png"],
    ['<link rel="mask-icon" href="/mask.svg"><link rel="icon" href="/a.png">', "https://site.example/a.png"],
    ['<link rel="stylesheet" href="/a.css"><linkedin rel="icon" href="/no.png">', null],
    ['<link rel="icon" href="http://site.example/a.png">', null],
    ['<link rel="icon" href="data:image/png;base64,AAAA"><link rel="icon" href="/a.png">', "https://site.example/a.png"],
    [`<link rel="icon" href="data:image/png;base64,${"A".repeat(100_000)}"><link rel="icon" href="/a.png">`, "https://site.example/a.png"],
    ['<link rel="icon" href="https://">', null],
    ['<link rel="icon" href="/cut-off', null],
    ["", null],
  ]) assert.equal(icon(html), expected, html.slice(0, 80));
});

test("an attribute is not read from a longer name that ends the same way", () => {
  assert.equal(icon('<link rel="icon" data-href="/wrong.png" href="/right.png">'), "https://site.example/right.png");
  assert.equal(icon('<link data-rel="icon" rel="stylesheet" href="/a.css">'), null);
  assert.equal(icon('<link rel="icon" data-sizes="999x999" href="/a.png"><link rel="icon" sizes="16x16" href="/b.png">'), "https://site.example/b.png");
});

test("hostile pages of the largest size are handled quickly", () => {
  const size = 256 * 1024; // MAX_HTML_BYTES in the site-icon route
  const fill = (piece) => piece.repeat(Math.ceil(size / piece.length)).slice(0, size);
  for (const [name, html] of Object.entries({
    "unclosed tags": fill("<link "), // took 13 seconds with the earlier pattern
    "unclosed tags, then one close": `${fill("<link ")}>`,
    "short closed tags": fill("<link>"),
    "icon tags": fill('<link rel="icon" href="/a">'),
    "one huge tag": `<link ${fill('rel="icon" ')}>`,
    "tags just under the length limit": fill(`<link ${"rel=".repeat(2000)}>`),
    "spaces after a name": fill(`<link rel${" ".repeat(8000)}>`),
    "open quotes": fill(`<link ${"rel='\"".repeat(1300)}>`),
    "many sizes": fill(`<link rel="icon" href="/a" sizes="${"9 ".repeat(4000)}">`),
    "almost tags": fill("<lin<li<l<"),
  })) {
    const started = performance.now();
    icon(html);
    const took = performance.now() - started;
    assert.ok(took < 1000, `${name}: ${Math.round(took)} ms`);
  }
});
