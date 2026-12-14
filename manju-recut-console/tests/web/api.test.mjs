import test from "node:test";
import assert from "node:assert/strict";

import { ApiError, request, shouldRetry, messageForStatus, describeError, withProject } from "../../web/js/api.js";

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

test("成功请求只打一次", async () => {
  let calls = 0;
  const data = await request("/api/health", {
    fetchImpl: async () => {
      calls += 1;
      return jsonResponse({ ok: true });
    },
  });
  assert.deepEqual(data, { ok: true });
  assert.equal(calls, 1);
});

test("404 是确定性错误：不重试且文案可读", async () => {
  let calls = 0;
  await assert.rejects(
    () =>
      request("/api/timeline?project=ghost", {
        retries: 2,
        fetchImpl: async () => {
          calls += 1;
          return jsonResponse({}, 404);
        },
      }),
    (err) => err instanceof ApiError && err.status === 404 && /项目不存在/.test(err.message)
  );
  assert.equal(calls, 1);
});

test("5xx 会按 retries 重试", async () => {
  let calls = 0;
  await assert.rejects(
    () =>
      request("/api/timeline", {
        retries: 1,
        baseDelayMs: 1,
        fetchImpl: async () => {
          calls += 1;
          return jsonResponse({}, 500);
        },
      }),
    /内部错误/
  );
  assert.equal(calls, 2);
});

test("网络失败会被包装成可读错误", async () => {
  await assert.rejects(
    () =>
      request("/api/projects", {
        retries: 0,
        fetchImpl: async () => {
          throw new Error("ECONNREFUSED");
        },
      }),
    /无法连接控制台/
  );
});

test("状态码文案与重试策略", () => {
  assert.match(messageForStatus(400), /参数不合法/);
  assert.match(messageForStatus(503), /内部错误/);
  assert.equal(shouldRetry(new ApiError("x", { status: 404 })), false);
  assert.equal(shouldRetry(new ApiError("x", { status: 502 })), true);
  assert.equal(shouldRetry(new ApiError("x", { status: null })), true);
});

test("describeError 覆盖未知值", () => {
  assert.match(describeError(new ApiError("项目不存在（404）", { status: 404 })), /项目不存在/);
  assert.match(describeError({ name: "AbortError" }), /超时/);
  assert.equal(typeof describeError(null), "string");
});

test("withProject 做 URL 编码", () => {
  assert.equal(withProject("/api/timeline", "a b"), "/api/timeline?project=a%20b");
});
