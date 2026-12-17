/* 项目选择的纯函数：下拉文案、当前项目优先级、状态条描述。
 * 不碰 DOM，node --test 直接覆盖（tests/web/projects.test.mjs）。
 */

export const DEMO_KIND = "demo";

/** 下拉文案：真实项目只显示项目名（不再挂 demo 标签）；demo 仍标明来源。 */
export function projectLabel(project) {
  if (!project) return "";
  const title = project.title || project.name || project.project_id || "";
  if (project.kind === DEMO_KIND) {
    return `${project.project_id || DEMO_KIND} · ${title}`;
  }
  return title;
}

/** 选择哪个项目：后端 current > 本地记住的 > 列表第一个；都没有返回 null。 */
export function pickProjectId(projects, { current = null, stored = null } = {}) {
  const ids = (projects || []).map((project) => project && project.project_id).filter(Boolean);
  if (current && ids.includes(current)) return current;
  if (stored && ids.includes(stored)) return stored;
  return ids.length ? ids[0] : null;
}

/** 状态条文案：项目名 + 轨数 +（真实项目的）目录，不暴露任何文件内容。 */
export function describeProject(project) {
  if (!project) return "";
  const parts = [project.title || project.name || project.project_id];
  if (project.kind === DEMO_KIND) parts.push("demo");
  if (project.track_count) parts.push(`${project.track_count} 轨`);
  if (project.kind !== DEMO_KIND && project.path) parts.push(project.path);
  return parts.filter(Boolean).join(" · ");
}
