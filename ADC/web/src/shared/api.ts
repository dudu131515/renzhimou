/// <reference types="vite/client" />

type Failure = {
  code: string;
  message: string;
  field_errors?: Record<string, string | string[]>;
  request_id?: string;
  details?: Record<string, unknown>;
};

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly error: Failure, public readonly actionKey?: string) {
    super(error.message);
  }
}

type RequestDetails = {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  actionKey?: string;
  signal?: AbortSignal;
  queueSearch?: string;
  onUploadProgress?: (percent: number) => void;
  onStreamEvent?: (event: unknown) => void;
};

let sessionGeneration = 0;

export function advanceSession() {
  sessionGeneration += 1;
}

export function captureScope() {
  const generation = sessionGeneration;
  return () => generation === sessionGeneration;
}

function expiredScope() {
  return new ApiError(409, { code: "SESSION_CHANGED", message: "工作范围已变更，请核对原操作结果。" });
}

function uploadBody(path: string, method: string, headers: Headers, body: FormData, details: RequestDetails) {
  return new Promise<Response>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    xhr.open(method, path);
    headers.forEach((value, name) => xhr.setRequestHeader(name, value));
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) details.onUploadProgress?.(Math.round(event.loaded * 100 / event.total));
    };
    xhr.onload = () => resolve(new Response(xhr.responseText, { status: xhr.status }));
    xhr.onerror = () => reject(new Error("Upload failed"));
    xhr.onabort = () => reject(new DOMException("Upload canceled", "AbortError"));
    xhr.onloadend = () => details.signal?.removeEventListener("abort", abort);
    if (details.signal?.aborted) {
      reject(new DOMException("Upload canceled", "AbortError"));
      return;
    }
    details.signal?.addEventListener("abort", abort, { once: true });
    xhr.send(body);
  });
}

async function readEventStream<T>(response: Response, generation: number, onEvent: (event: unknown) => void): Promise<T> {
  const reader = response.body?.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    if (!reader) throw new Error("Missing stream");
    for (;;) {
      const { value, done } = await reader.read();
      if (generation !== sessionGeneration) throw expiredScope();
      buffer += decoder.decode(value, { stream: !done });
      let newline = buffer.indexOf("\n");
      while (newline >= 0) {
        const line = buffer.slice(0, newline).trim();
        buffer = buffer.slice(newline + 1);
        newline = buffer.indexOf("\n");
        if (!line) continue;
        const event = JSON.parse(line) as { type: string; message?: unknown; code?: string };
        if (event.type === "error") {
          if (event.code === "PERMISSION_DENIED") window.dispatchEvent(new Event("adc:permission-denied"));
          throw new ApiError(event.code === "PERMISSION_DENIED" ? 403 : 400,
            { code: event.code ?? "SERVICE_UNAVAILABLE", message: String(event.message) });
        }
        onEvent(event);
        if (event.type === "result") return event.message as T;
      }
      if (done) break;
    }
    throw new Error("Incomplete response");
  } catch (error) {
    if (error instanceof ApiError || error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, { code: "RESULT_UNKNOWN", message: "回复连接中断，请刷新对话查看已保存的消息。" });
  } finally {
    if (reader) void reader.cancel().catch(() => undefined);
  }
}

async function send<T>(path: string, details: RequestDetails, generation: number, csrf?: string): Promise<T> {
  const { method = "GET", body, actionKey, signal } = details;
  const headers = new Headers({ Accept: details.onStreamEvent ? "application/x-ndjson, application/json" : "application/json" });
  const multipart = body instanceof FormData;
  if (body !== undefined && !multipart) headers.set("Content-Type", "application/json");
  if (csrf) headers.set("X-CSRFToken", csrf);
  if (actionKey) headers.set("Idempotency-Key", actionKey);
  if (details.queueSearch) headers.set("X-ADC-Queue-Search", encodeURIComponent(details.queueSearch));
  let response: Response;
  try {
    response = multipart && details.onUploadProgress
      ? await uploadBody("/api/v1" + path, method, headers, body, details)
      : await fetch("/api/v1" + path, {
      credentials: "same-origin", method, headers, signal,
      body: body === undefined || multipart ? body : JSON.stringify(body),
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    const read = method === "GET";
    throw new ApiError(0, {
      code: read ? "NETWORK_ERROR" : "RESULT_UNKNOWN",
      message: read ? "连接中断，请重试查询。" : "办理结果待核对，请先查询原操作。",
    }, actionKey);
  }
  if (generation !== sessionGeneration && !path.startsWith("/auth/")) throw expiredScope();
  if (response.status === 204) return undefined as T;
  if (details.onStreamEvent && response.ok && response.headers.get("Content-Type")?.includes("application/x-ndjson")) {
    return readEventStream<T>(response, generation, details.onStreamEvent);
  }
  const payload = await response.json().catch(() => null);
  if (generation !== sessionGeneration && !path.startsWith("/auth/")) throw expiredScope();
  const hasData = payload && typeof payload === "object" && "data" in payload;
  if (!response.ok || !hasData) {
    if (!signal?.aborted && generation === sessionGeneration && !path.startsWith("/auth/")) {
      if (response.status === 401) window.dispatchEvent(new Event("adc:session-expired"));
      if (response.status === 403 && payload?.error?.code === "PERMISSION_DENIED") {
        window.dispatchEvent(new Event("adc:permission-denied"));
      }
    }
    if (method !== "GET" && (response.status >= 500 || response.ok)) {
      throw new ApiError(response.status, { code: "RESULT_UNKNOWN", message: "办理结果待核对，请先查询原操作。" }, actionKey);
    }
    throw new ApiError(response.status, payload?.error ?? {
      code: "SERVICE_UNAVAILABLE", message: "暂时无法取得办理结果。",
    }, actionKey);
  }
  return payload.data as T;
}

export async function request<T>(path: string, details: RequestDetails = {}): Promise<T> {
  if (import.meta.env.VITE_ADC_STATIC_PREVIEW === "1") {
    throw new ApiError(0, {code:"PREVIEW_TRANSPORT_REQUIRED",message:"此页面需要合成演示适配器。"});
  }
  const generation = sessionGeneration;
  if (!details.method || details.method === "GET") return send<T>(path, details, generation);
  const { csrf_token } = await send<{ csrf_token: string }>("/auth/web/csrf", { signal: details.signal }, generation);
  if (generation !== sessionGeneration && !path.startsWith("/auth/")) throw expiredScope();
  return send<T>(path, details, generation, csrf_token);
}

export async function checkThenRetry<T>(lookup: () => Promise<T>, retry: () => Promise<T>): Promise<T> {
  try {
    return await lookup();
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 404) throw error;
    return retry();
  }
}
