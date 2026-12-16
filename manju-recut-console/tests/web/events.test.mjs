/* 前端纯逻辑测试：A02/KFN/TRN 的白名单、时刻解析、拖拽限位（不依赖 DOM）。 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  BGM_FIELDS,
  KFN_KINDS,
  TRN_KINDS,
  bgmBounds,
  buildPatch,
  eventTimeOf,
  parseNumber,
  trnMaxDuration,
} from "../../web/js/edit/events.js";

const units = [
  { unit_id: "U1", lens_id: "L1", t0: 0, dur: 2 },
  { unit_id: "U2", lens_id: "L1", t0: 2, dur: 2 },
  { unit_id: "U3", lens_id: "L2", t0: 4, dur: 4 },
];

test("白名单与后端 recut/edit.py 一致", () => {
  assert.deepEqual(BGM_FIELDS, ["in_s", "out_s", "gain", "fade_in_s", "fade_out_s"]);
  assert.deepEqual(KFN_KINDS, ["push_in", "shake", "hold"]);
  assert.deepEqual(TRN_KINDS, ["cut", "dissolve", "fade"]);
});

test("parseNumber 只接受有限数", () => {
  assert.equal(parseNumber("1.5"), 1.5);
  assert.equal(parseNumber(""), null);
  assert.equal(parseNumber("abc"), null);
  assert.equal(parseNumber(null), null);
});

test("buildPatch 丢掉白名单外的键、保留 kind 字符串", () => {
  const result = buildPatch(["in_s", "gain"], { in_s: "3.5", gain: "0.4", t0: "9" });
  assert.equal(result.ok, true);
  assert.deepEqual(result.patch, { in_s: 3.5, gain: 0.4 });

  const kind = buildPatch(["kind"], { kind: "shake" });
  assert.deepEqual(kind.patch, { kind: "shake" });
});

test("buildPatch 遇到非数字/空 patch 直接报错", () => {
  assert.equal(buildPatch(["gain"], { gain: "abc" }).ok, false);
  assert.equal(buildPatch(["kind"], { kind: "" }).ok, false);
  assert.equal(buildPatch(["gain"], { out_s: "1" }).ok, false);
});

test("eventTimeOf：显式 t 优先，其次 t0，最后 at/target + offset", () => {
  assert.equal(eventTimeOf({ t: 6.5, at: "U1" }, units), 6.5);
  assert.equal(eventTimeOf({ t0: 3.25 }, units), 3.25);
  assert.equal(eventTimeOf({ at: "U3", offset_s: 1.5 }, units), 5.5);
  assert.equal(eventTimeOf({ target: "L2", offset_s: 0.5 }, units), 4.5);
  assert.equal(eventTimeOf({ at: "U404" }, units), null);
});

test("bgmBounds 给出前后段的边界", () => {
  const events = [
    { event_id: "B0", t0: 0, dur: 4 },
    { event_id: "B1", t0: 4, dur: 6 },
    { event_id: "B2", t0: 10, dur: 2 },
  ];
  const bounds = bgmBounds(events, "B1", 24);
  assert.equal(bounds.lo, 4);
  assert.equal(bounds.hi, 10);
  assert.equal(bounds.start, 4);
  assert.equal(bounds.end, 10);

  const tail = bgmBounds(events, "B2", 24);
  assert.equal(tail.lo, 10);
  assert.equal(tail.hi, Number.POSITIVE_INFINITY);

  assert.equal(bgmBounds(events, "nope", 24), null);
});

test("trnMaxDuration 取前后剪段时长的较小值", () => {
  const event = { at: "U3", kind: "dissolve", dur: 0.6 };
  assert.equal(trnMaxDuration(units, event), 2);
  assert.equal(trnMaxDuration(units, { at: "U1" }), 0);
  assert.equal(trnMaxDuration(units, { at: "U404" }), 0);
});
