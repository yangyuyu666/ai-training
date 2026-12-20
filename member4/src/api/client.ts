export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface RequestOptions extends RequestInit {
  timeoutMs?: number;
}

export async function requestJson<T>(url: string, options: RequestOptions = {}): Promise<T> {
  const { timeoutMs = 15000, headers, signal: externalSignal, ...rest } = options;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  try {
    const isFormData = typeof FormData !== 'undefined' && rest.body instanceof FormData;
    const hasJsonBody = rest.body !== undefined && !isFormData;
    const mergedHeaders: HeadersInit = hasJsonBody
      ? { 'Content-Type': 'application/json', ...(headers || {}) }
      : { ...(headers || {}) };

    const response = await fetch(url, {
      ...rest,
      headers: mergedHeaders,
      signal: controller.signal,
    });

    const text = await response.text();
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { detail: text };
      }
    }

    if (!response.ok) {
      if (payload && typeof payload === 'object') {
        const obj = payload as Record<string, unknown>;
        // Module A format: { error: { code, message, details } }
        if (obj.error && typeof obj.error === 'object') {
          const errObj = obj.error as Record<string, unknown>;
          throw new ApiError(
            response.status,
            String(errObj.code || `HTTP_${response.status}`),
            String(errObj.message || `请求失败 (${response.status})`),
            errObj.details
          );
        }
        // FastAPI default format: { detail: ... }
        if (obj.detail !== undefined) {
          const msg =
            typeof obj.detail === 'string' ? obj.detail : JSON.stringify(obj.detail);
          throw new ApiError(response.status, `HTTP_${response.status}`, msg, obj.detail);
        }
      }
      throw new ApiError(response.status, `HTTP_${response.status}`, `请求失败 (HTTP ${response.status})`);
    }

    return payload as T;
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === 'AbortError') {
      if (!timedOut && externalSignal?.aborted) {
        throw new ApiError(0, 'ABORTED', '请求已取消');
      }
      throw new ApiError(408, 'REQUEST_TIMEOUT', '请求超时，请检查后端服务状态或稍后重试');
    }
    throw new ApiError(
      0,
      'NETWORK_ERROR',
      err instanceof Error ? `无法连接后端服务：${err.message}` : '无法连接后端服务'
    );
  } finally {
    clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }
}
