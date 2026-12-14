import test from "node:test";
import assert from "node:assert/strict";

import { num, seconds, clock, ratio, deltaMs, energyHeights, unresolvedSummary } from "../../web/js/format.js";

test("num 对非数字给占位符", () => {
  assert.equal(num(1.2345, 2), "1.23");
  assert.equal(num(undefined), "—");
  assert.equal(num(Number.NaN), "—");
});

test("seconds 带单位", () => {
  assert.equal(seconds(4, 1), "4.0s");
  assert.equal(seconds(null), "—s");
});

test("clock 把秒转成 m:ss.s", () => {
  assert.equal(clock(72), "1:12.0");
  assert.equal(clock(9.44), "0:09.4");
  assert.equal(clock(-1), "—");
});

test("ratio 取整百分比", () => {
  assert.equal(ratio(0.876), "88%");
  assert.equal(ratio(undefined), "—");
});

test("deltaMs 带正负号", () => {
  assert.equal(deltaMs(-200), "-200ms");
  assert.equal(deltaMs(35), "+35ms");
  assert.equal(deltaMs(0), "0ms");
});

test("energyHeights 以 1.0 为上限归一化，并给最小值兜底", () => {
  const bars = energyHeights([0.35, 0.55, 0.85, 0.45]);
  assert.equal(bars.length, 4);
  assert.equal(Math.max(...bars), 85);
  assert.ok(Math.min(...bars) >= 8);
  assert.deepEqual(energyHeights([]), []);
  // 超过上限时按实际最大值归一，避免柱体溢出
  assert.equal(Math.max(...energyHeights([0.2, 1.6])), 100);
});

test("unresolvedSummary 把 null 时刻计为未解析", () => {
  const summary = unresolvedSummary([{ t0: 0 }, { t0: null }, { t0: undefined }, { t0: 3 }]);
  assert.deepEqual(summary, { unresolved: 2, total: 4 });
  assert.deepEqual(unresolvedSummary(undefined), { unresolved: 0, total: 0 });
});
