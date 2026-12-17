import test from "node:test";
import assert from "node:assert/strict";

import { projectLabel, pickProjectId, describeProject } from "../../web/js/projects.js";

const OPENED = {
  project_id: "p161335b5c8dc",
  title: "DEMO_EP01",
  kind: "opened",
  track_count: 10,
  path: "G:\\二创视频\\DEMO_EP01",
  valid: true,
};

const DEMO = {
  project_id: "demo",
  title: "漫剧重剪 · 演示项目",
  kind: "demo",
  valid: true,
};

test("projectLabel：真实项目只显示名字，不挂 demo 标签", () => {
  assert.equal(projectLabel(OPENED), "DEMO_EP01");
  assert.ok(!projectLabel(OPENED).includes("· demo"));
});

test("projectLabel：demo 仍标明来源", () => {
  assert.equal(projectLabel(DEMO), "demo · 漫剧重剪 · 演示项目");
});

test("projectLabel：缺 title 时回落到 name / project_id", () => {
  assert.equal(projectLabel({ project_id: "p1", name: "剧名" }), "剧名");
  assert.equal(projectLabel({ project_id: "p1" }), "p1");
  assert.equal(projectLabel(null), "");
});

test("pickProjectId：后端 current 优先", () => {
  assert.equal(pickProjectId([OPENED, DEMO], { current: "demo", stored: OPENED.project_id }), "demo");
});

test("pickProjectId：current 失效时用本地记忆", () => {
  assert.equal(pickProjectId([OPENED, DEMO], { current: "gone", stored: "demo" }), "demo");
});

test("pickProjectId：都没有时取第一个；空列表返回 null", () => {
  assert.equal(pickProjectId([OPENED, DEMO], { current: null, stored: "gone" }), OPENED.project_id);
  assert.equal(pickProjectId([], {}), null);
  assert.equal(pickProjectId(null), null);
});

test("describeProject：真实项目带轨数与目录，demo 不带路径", () => {
  const real = describeProject(OPENED);
  assert.match(real, /DEMO_EP01/);
  assert.match(real, /10 轨/);
  assert.match(real, /G:\\二创视频\\DEMO_EP01/);
  assert.ok(!real.includes("· demo"));

  const demo = describeProject(DEMO);
  assert.match(demo, /demo/);
  assert.doesNotMatch(demo, /轨/);
  assert.equal(describeProject(null), "");
});
