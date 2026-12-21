/**
 * Centralised HTTP client configuration, error types, and TTL cache for
 * Future Cities AI backend API calls.
 */

export const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export function getApiBaseUrl(): string {
  const configured =
    typeof process !== "undefined"
      ? process.env.NEXT_PUBLIC_API_BASE_URL
      : undefined;
  return (configured && configured.trim() ? configured.trim() : DEFAULT_API_BASE_URL).replace(
    /\/+$/,
    "",
  );
}

export class BackendApiError extends Error {
  readonly status: number;
  readonly endpoint: string;
  readonly detail: string;
  readonly isNetworkError: boolean;
  readonly isServiceUnavailable: boolean;

  constructor(params: {
    message: string;
    status: number;
    endpoint: string;
    detail?: string;
    isNetworkError?: boolean;
  }) {
    super(params.message);
    this.name = "BackendApiError";
    this.status = params.status;
    this.endpoint = params.endpoint;
    this.detail = params.detail ?? params.message;
    this.isNetworkError = Boolean(params.isNetworkError);
    this.isServiceUnavailable = params.status === 503 || Boolean(params.isNetworkError);
  }
}

export interface ApiRequestOptions {
  baseUrl?: string;
  timeoutMs?: number;
  signal?: AbortSignal;
  bypassCache?: boolean;
  cacheTtlMs?: number;
  fetchImpl?: typeof fetch;
}

interface CacheEntry<T> {
  value: T;
  expiresAt: number;
}

export class ApiResponseCache {
  private readonly store = new Map<string, CacheEntry<unknown>>();
  private readonly inFlight = new Map<string, Promise<unknown>>();

  get<T>(key: string, now = Date.now()): T | undefined {
    const entry = this.store.get(key);
    if (!entry) {
      return undefined;
    }
    if (entry.expiresAt <= now) {
      this.store.delete(key);
      return undefined;
    }
    return entry.value as T;
  }

  set<T>(key: string, value: T, ttlMs: number, now = Date.now()): void {
    if (ttlMs <= 0) {
      return;
    }
    this.store.set(key, { value, expiresAt: now + ttlMs });
  }

  getInFlight<T>(key: string): Promise<T> | undefined {
    return this.inFlight.get(key) as Promise<T> | undefined;
  }

  setInFlight<T>(key: string, promise: Promise<T>): void {
    this.inFlight.set(key, promise);
    promise
      .finally(() => {
        if (this.inFlight.get(key) === promise) {
          this.inFlight.delete(key);
        }
      })
      .catch(() => {});
  }

  clear(): void {
    this.store.clear();
    this.inFlight.clear();
  }
}

export const sharedApiCache = new ApiResponseCache();

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      const body = (await response.json()) as { detail?: unknown; message?: unknown };
      if (typeof body.detail === "string" && body.detail.trim()) {
        return body.detail;
      }
      if (typeof body.message === "string" && body.message.trim()) {
        return body.message;
      }
      return JSON.stringify(body);
    }
    const text = await response.text();
    return text.trim() || response.statusText || `HTTP ${response.status}`;
  } catch {
    return response.statusText || `HTTP ${response.status}`;
  }
}

export async function fetchBackendJson<T>(
  path: string,
  init?: RequestInit,
  options: ApiRequestOptions = {},
): Promise<T> {
  const baseUrl = (options.baseUrl ?? getApiBaseUrl()).replace(/\/+$/, "");
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;
  const method = (init?.method ?? "GET").toUpperCase();
  const canCache = method === "GET" && !options.bypassCache && (options.cacheTtlMs ?? 0) > 0;
  const cacheKey = `${method}:${url}`;

  if (canCache) {
    const cached = sharedApiCache.get<T>(cacheKey);
    if (cached !== undefined) {
      return cached;
    }
    const existing = sharedApiCache.getInFlight<T>(cacheKey);
    if (existing) {
      return existing;
    }
  }

  const fetchFn = options.fetchImpl ?? fetch;
  const timeoutMs = options.timeoutMs ?? 20_000;

  const runRequest = async (): Promise<T> => {
    const controller = new AbortController();
    const onExternalAbort = () => controller.abort();
    if (options.signal) {
      if (options.signal.aborted) {
        controller.abort();
      } else {
        options.signal.addEventListener("abort", onExternalAbort, { once: true });
      }
    }
    const timer =
      timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : undefined;

    try {
      const response = await fetchFn(url, {
        ...init,
        method,
        headers: {
          Accept: "application/json",
          ...(init?.body ? { "Content-Type": "application/json" } : {}),
          ...(init?.headers ?? {}),
        },
        signal: controller.signal,
      });

      if (!response.ok) {
        const detail = await parseErrorDetail(response);
        throw new BackendApiError({
          message: `Backend request failed (${response.status}) for ${normalizedPath}: ${detail}`,
          status: response.status,
          endpoint: normalizedPath,
          detail,
        });
      }

      const data = (await response.json()) as T;
      if (canCache && options.cacheTtlMs) {
        sharedApiCache.set(cacheKey, data, options.cacheTtlMs);
      }
      return data;
    } catch (error) {
      if (error instanceof BackendApiError) {
        throw error;
      }
      const message =
        error instanceof Error ? error.message : "Network request failed";
      throw new BackendApiError({
        message: `Unable to reach backend at ${normalizedPath}: ${message}`,
        status: 0,
        endpoint: normalizedPath,
        detail: message,
        isNetworkError: true,
      });
    } finally {
      if (timer !== undefined) {
        clearTimeout(timer);
      }
      if (options.signal) {
        options.signal.removeEventListener("abort", onExternalAbort);
      }
    }
  };

  const promise = runRequest();
  if (canCache) {
    sharedApiCache.setInFlight(cacheKey, promise);
  }
  return promise;
}
