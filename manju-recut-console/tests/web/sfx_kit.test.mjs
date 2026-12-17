import test from "node:test";
import assert from "node:assert/strict";

import { filterEntries, suggestedAt } from "../../web/js/sfx_kit.js";

const ENTRIES = [
  {
    id: "whoosh-fast-hard",
    category: "whooshes",
    duration: 0.252,
    fits_seconds: [0.12, 0.44],
    sync: { at: 0.092 },
    under_voiceover_db: -4,
    tags: ["whoosh", "transition", "quick"],
    use_for: ["Whip pans", "Fast cuts"],
    avoid_for: ["On top of speech"],
  },
  {
    id: "impact-soft",
    category: "impacts",
    duration: 1.2,
    fits_seconds: null,
    sync: { at: 0.2 },
    under_voiceover_db: -6,
    tags: ["impact", "hit"],
    use_for: ["Landing"],
    avoid_for: ["Calm scenes"],
  },
];

test("filterEntries 按分类/搜索/时长/标签/适配时长过滤", () => {
  assert.deepEqual(filterEntries(ENTRIES, { category: "whooshes" }).map((e) => e.id), [
    "whoosh-fast-hard",
  ]);
  assert.deepEqual(filterEntries(ENTRIES, { query: "speech" }).map((e) => e.id), [
    "whoosh-fast-hard",
  ]);
  assert.deepEqual(filterEntries(ENTRIES, { minDuration: 0.5 }).map((e) => e.id), ["impact-soft"]);
  assert.deepEqual(filterEntries(ENTRIES, { maxDuration: 0.5 }).map((e) => e.id), [
    "whoosh-fast-hard",
  ]);
  assert.deepEqual(filterEntries(ENTRIES, { tag: "impact" }).map((e) => e.id), ["impact-soft"]);
});

test("filterEntries 的 fits_seconds 为 null 时不冒充适配", () => {
  assert.deepEqual(filterEntries(ENTRIES, { fit: 0.3 }).map((e) => e.id), ["whoosh-fast-hard"]);
  assert.deepEqual(filterEntries(ENTRIES, { fit: 1.0 }), []);
});

test("suggestedAt 计算 at = moment - sync.at", () => {
  assert.equal(suggestedAt(10, 0.092), 9.908);
  assert.equal(suggestedAt(0.5, 0.2), 0.3);
  assert.equal(suggestedAt("bad", 0.2), null);
  assert.equal(suggestedAt(10, undefined), null);
});
