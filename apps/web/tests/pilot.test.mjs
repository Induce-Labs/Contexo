// Run with: node --test tests/pilot.test.mjs  (Node 22.18 or later reads the TypeScript directly)
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { emptyMessage, kindOptions, summary, withTimeout } from "../src/components/brain/view-state.ts";
import { extractionErrorMessage } from "../src/lib/extraction-error.ts";
import { searchResultTarget } from "../src/lib/search-result-target.ts";

test("a result with a web page opens it", () => {
  assert.deepEqual(searchResultTarget({ id: "1", source_url: "https://example.test/a" }),
    { href: "https://example.test/a", external: true });
});

test("a result without a web page opens the item's own view", () => {
  for (const source_url of [null, "", "  ", "file:///c/report.pdf", "javascript:alert(1)"]) {
    assert.deepEqual(searchResultTarget({ id: "abc", source_url }), { href: "/search/items/abc", external: false });
  }
});

test("no subject filters are offered when there are no subjects", () => {
  assert.deepEqual(kindOptions({ concepts: 0, entities: 0, topics: 0 }, ""), []);
  assert.deepEqual(kindOptions(null, ""), []);
});

test("only kinds that exist are offered, and a chosen one stays", () => {
  const values = (counts, selected) => kindOptions(counts, selected).map(option => option.value);
  assert.deepEqual(values({ concepts: 0, entities: 0, topics: 3 }, ""), ["", "item", "topic"]);
  assert.deepEqual(values({ concepts: 0, entities: 0, topics: 0 }, "concept"), ["", "item", "concept"]);
});

test("an empty canvas always says why", () => {
  assert.equal(emptyMessage({ items: 2, filtered: true, isolated: null }), null);
  assert.equal(emptyMessage({ items: 0, filtered: true, isolated: "Work" }), "Nothing matches these filters.");
  assert.equal(emptyMessage({ items: 0, filtered: false, isolated: "Work" }), "No items in Work yet.");
  assert.equal(emptyMessage({ items: 0, filtered: false, isolated: null }), "No items in your Collections yet.");
});

test("a details request fails instead of loading for ever", async () => {
  await assert.rejects(withTimeout(new Promise(() => {}), 10), /took too long/);
  await assert.rejects(withTimeout(Promise.reject(new Error("Request failed")), 1000), /Request failed/);
  assert.equal(await withTimeout(Promise.resolve("ok"), 1000), "ok");
});

test("the totals line leaves out kinds that do not exist", () => {
  assert.equal(summary({ spaces: 1, items: 2, concepts: 0, entities: 0, topics: 0 }), "1 Collection · 2 items");
  assert.equal(summary({ spaces: 2, items: 1, concepts: 0, entities: 1, topics: 3 }), "2 Collections · 1 item · 1 entity · 3 topics");
});

test("AI processing is offered only by an explicit build flag, and every opt-in screen checks it", () => {
  const read = path => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");
  assert.match(read("lib/features.ts"), /NEXT_PUBLIC_BRAIN_AI === "true"/);
  assert.match(read("app/(dashboard)/brain/settings/page.tsx"), /if \(!brainAiOffered\) redirect\("\/brain"\)/);
  const sources = readdirSync(new URL("../src", import.meta.url), { recursive: true }).filter(path => /\.tsx?$/.test(path));
  for (const path of sources) {
    for (const line of read(path.replaceAll("\\", "/")).split("\n")) {
      if (line.includes('href="/brain/settings"')) assert.match(line, /brainAiOffered &&/, path);
    }
  }
});

test("every failure code a worker can store is shown as its own sentence", () => {
  const sql = readFileSync(new URL("../../../db/migrations/055_source_failure_codes.sql", import.meta.url), "utf8");
  const codes = sql.match(/p_error NOT IN \(([^)]*)\)/)[1].match(/[a-z_]+/g);
  assert.ok(codes.length >= 9);
  for (const code of [...codes, "lease_expired", "no_space_membership"]) {
    const message = extractionErrorMessage(code);
    assert.match(message, /^[A-Z].* .*\.$/);
    assert.notEqual(message, extractionErrorMessage("some_new_code"), code);
  }
});

test("an unknown code is hidden and an existing sentence is kept", () => {
  assert.equal(extractionErrorMessage("some_new_code"), "This item could not be read.");
  const sentence = "OCR failed on 2 scanned page(s).";
  assert.equal(extractionErrorMessage(sentence), sentence);
});
