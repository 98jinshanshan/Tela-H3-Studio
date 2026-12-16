/* 前端纯逻辑测试：吸附 / 帧量化 / 历史合并（不依赖 DOM）。 */

import test from "node:test";
import assert from "node:assert/strict";

import { SNAP_PX, clampEdge, collectSnapTargets, quantize, snapDelta } from "../../web/js/edit/snap.js";
import { COALESCE_MS, History } from "../../web/js/edit/history.js";

const units = [
  { unit_id: "U1", t0: 0, dur: 2 },
  { unit_id: "U2", t0: 2, dur: 2 },
  { unit_id: "U3", t0: 4, dur: 4 },
];

test("quantize 用 half-up，并与后端 floor(t*fps+0.5) 一致", () => {
  assert.equal(quantize(1.03, 24), 1.041667);
  assert.equal(quantize(1 / 48, 24), 0.041667);
  assert.equal(quantize(0, 24), 0);
  assert.equal(quantize(Number.NaN, 24), null);
  assert.equal(quantize(1, 0), 1); // fps 非法时退回 24
});

test("collectSnapTargets 收集 0 + 两端 + 播放头", () => {
  const targets = collectSnapTargets(units, { playhead: 3.5 });
  assert.deepEqual(targets, [0, 0, 2, 2, 4, 4, 8, 3.5]);
});

test("snapDelta 取阈值内最近的一对", () => {
  const result = snapDelta([1.96], [0, 2, 4], SNAP_PX / 100);
  assert.ok(result);
  assert.equal(result.target, 2);
  assert.ok(Math.abs(result.delta - 0.04) < 1e-9);
});

test("snapDelta 超出阈值返回 null（按住时不吸附）", () => {
  assert.equal(snapDelta([1.5], [0, 2], 0.05), null);
  assert.equal(snapDelta([1.5], [0, 2], 0), null);
});

test("clampEdge 处理无穷上界与倒置区间", () => {
  assert.equal(clampEdge(5, { lo: 0, hi: Number.POSITIVE_INFINITY }), 5);
  assert.equal(clampEdge(-1, { lo: 0, hi: 9 }), 0);
  assert.equal(clampEdge(5, { lo: 8, hi: 4 }), 8);
});

test("History：初始快照不可 undo，也不可 redo", () => {
  const history = new History();
  history.reset({ a: 1 });
  assert.equal(history.canUndo(), false);
  assert.equal(history.canRedo(), false);
  assert.equal(history.undo(), null);
  assert.equal(history.current().a, 1);
});

test("History：push / undo / redo 走同一份快照链", () => {
  const history = new History();
  history.reset({ step: 0 });
  history.push({ step: 1 }, null, 1000);
  history.push({ step: 2 }, null, 2000);
  assert.equal(history.canUndo(), true);
  assert.deepEqual(history.undo(), { step: 1 });
  assert.deepEqual(history.undo(), { step: 0 });
  assert.equal(history.canUndo(), false);
  assert.deepEqual(history.redo(), { step: 1 });
  assert.deepEqual(history.redo(), { step: 2 });
});

test("History：同 key 的连续操作在 0.8s 内只留一步", () => {
  const history = new History();
  history.reset({ v: 0 });
  history.push({ v: 1 }, "trim:U1:tail", 1000);
  const merged = history.push({ v: 2 }, "trim:U1:tail", 1000 + COALESCE_MS - 1);
  assert.equal(merged, false);
  assert.equal(history.size, 2); // 初始 + burst 前状态
  assert.deepEqual(history.undo(), { v: 0 });

  // 超过窗口就重新计一步
  const history2 = new History();
  history2.reset({ v: 0 });
  history2.push({ v: 1 }, "trim:U1:tail", 1000);
  assert.equal(history2.push({ v: 2 }, "trim:U1:tail", 1000 + COALESCE_MS + 1), true);
  assert.equal(history2.size, 3);
});

test("History：不同 key 不会被合并", () => {
  const history = new History();
  history.reset({ v: 0 });
  history.push({ v: 1 }, "trim:U1:tail", 1000);
  assert.equal(history.push({ v: 2 }, "trim:U2:tail", 1010), true);
  assert.equal(history.size, 3);
});

test("History：超过上限时丢最旧的快照，保留步数上限", () => {
  const history = new History({ limit: 3 });
  history.reset({ v: 0 });
  for (let i = 1; i <= 6; i += 1) history.push({ v: i }, null, i * 1000);
  assert.equal(history.size, 4); // limit + 初始快照
  assert.equal(history.canUndo(), true);
  assert.deepEqual(history.current(), { v: 6 });
});

test("History：undo 之后 push 会截断 redo 分支", () => {
  const history = new History();
  history.reset({ v: 0 });
  history.push({ v: 1 }, null, 1000);
  history.push({ v: 2 }, null, 2000);
  history.undo();
  history.push({ v: 9 }, null, 3000);
  assert.equal(history.canRedo(), false);
  assert.deepEqual(history.current(), { v: 9 });
  assert.equal(history.size, 3);
});
