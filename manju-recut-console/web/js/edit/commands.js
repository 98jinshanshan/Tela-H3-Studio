/* 编辑命令 → HTTP：单条命令、不做自动重试（避免写两次）。契约见 docs/EDIT_PROTOCOL.md。 */

import { request } from "../api.js";

export const APPLY_PATH = "/api/timeline/apply";

export function applyTimelineCommand({ project, revision, command, fetchImpl = null }) {
  const path = `${APPLY_PATH}?project=${encodeURIComponent(project)}`;
  return request(path, {
    method: "POST",
    body: { base_revision: revision, command },
    retries: 0,
    timeoutMs: 8000,
    fetchImpl,
  });
}
