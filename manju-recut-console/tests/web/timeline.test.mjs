import test from "node:test";
import assert from "node:assert/strict";

import {
  TRACKS,
  rulerStep,
  pxPerSecond,
  blockGeometry,
  shouldShowText,
  slotColor,
} from "../../web/js/timeline.js";

test("九条轨的顺序与键名固定", () => {
  assert.deepEqual(
    TRACKS.map((track) => track.key),
    ["slots", "v01", "kfn", "fx", "trn", "flt", "narration", "bgm", "beat_sfx"]
  );
});

test("比例尺随时间跨度收敛", () => {
  assert.equal(rulerStep(72), 10);
  assert.equal(rulerStep(180), 30);
  assert.equal(rulerStep(300), 60);
  assert.equal(rulerStep(900), 120);
});

test("pxPerSecond 保证最小像素密度", () => {
  assert.ok(pxPerSecond(72) >= 14);
  assert.ok(pxPerSecond(0) >= 14);
  assert.ok(pxPerSecond(10, 1240) > pxPerSecond(100, 1240));
});

test("blockGeometry 给极小事件留最小宽度", () => {
  // dur 缺失时按 0.4s 兜底（0 是 falsy，不能当真实时长）
  const missing = blockGeometry({ t0: 10 }, 16);
  assert.equal(missing.left, 160);
  assert.equal(missing.width, 6.4);

  // 极短但非零的事件，宽度被抬到 3px，至少可点
  const tiny = blockGeometry({ t0: 10, dur: 0.1 }, 16);
  assert.equal(tiny.width, 3);

  const wide = blockGeometry({ t0: 10, dur: 2 }, 16);
  assert.equal(wide.width, 32);
});

test("块宽超过阈值才写字", () => {
  assert.equal(shouldShowText(46), true);
  assert.equal(shouldShowText(45), false);
});

test("镜槽颜色回落到状态色表", () => {
  assert.equal(slotColor({ state: "selected" }, { selected: "#2fbf85" }), "#2fbf85");
  assert.match(slotColor({ state: "ghost" }, {}), /var\(--color-line-strong\)/);
});
