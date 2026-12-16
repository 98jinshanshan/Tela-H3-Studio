/* API 客户端：超时、有限重试、错误语义化。
 * 契约来源：docs/API_CONTRACT.md（本文件只允许出现契约里列出的路径）。
 */

export class ApiError extends Error {
  constructor(message, { status = null, path = "", cause = null, code = null, revision = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.path = path;
    this.cause = cause;
    this.code = code;
    this.revision = revision;
  }
}

const MESSAGES = {
  400: "请求参数不合法（400）",
  404: "项目不存在（404）",
  405: "该接口不支持此方法（405）",
  409: "数据已被别处修改（409），请刷新后重试",
  500: "控制台内部错误（500）",
};

export function messageForStatus(status) {
  if (MESSAGES[status]) return MESSAGES[status];
  if (status >= 500) return `控制台内部错误（${status}）`;
  return `请求失败（${status}）`;
}

export function describeError(err) {
  if (err instanceof ApiError) return err.message;
  if (err && err.name === "AbortError") return "请求超时，控制台没有在预期时间内应答";
  if (err && err.message) return err.message;
  return "未知错误";
}

/** 可重试：网络层失败、超时、5xx。4xx 是确定性问题，重试没有意义。 */
export function shouldRetry(err) {
  if (err instanceof ApiError) return err.status === null || err.status >= 500;
  return true;
}

export async function request(path, options = {}) {
  const {
    retries = 2,
    timeoutMs = 6000,
    baseDelayMs = 180,
    fetchImpl = null,
    signal = null,
    method = "GET",
    body = null,
  } = options;

  let lastError = null;
  const call = fetchImpl || globalThis.fetch; // 允许调用方显式传 null（默认走全局 fetch）
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const onAbort = () => controller.abort();
    if (signal) signal.addEventListener("abort", onAbort, { once: true });
    try {
      const init = {
        method,
        headers: { Accept: "application/json" },
        cache: "no-store",
        signal: controller.signal,
      };
      if (body !== null) {
        init.headers["Content-Type"] = "application/json";
        init.body = JSON.stringify(body);
      }
      const response = await call(path, init);
      const payload = typeof response.json === "function" ? await response.json().catch(() => null) : null;
      if (!response.ok) {
        // 后端写了 {ok:false, code, error} 时优先用它的文案，避免"参数不合法"掩盖真实原因。
        const message = (payload && payload.error) || messageForStatus(response.status);
        throw new ApiError(message, {
          status: response.status,
          path,
          code: payload && payload.code,
          revision: payload && payload.revision,
        });
      }
      return payload;
    } catch (err) {
      lastError =
        err instanceof ApiError
          ? err
          : new ApiError("无法连接控制台，请确认服务是否在运行", { path, cause: err });
      if (attempt >= retries || !shouldRetry(lastError)) break;
      await new Promise((resolve) => setTimeout(resolve, baseDelayMs * (attempt + 1)));
    } finally {
      clearTimeout(timer);
      if (signal) signal.removeEventListener("abort", onAbort);
    }
  }
  throw lastError;
}

export function withProject(path, project) {
  return `${path}?project=${encodeURIComponent(project)}`;
}
