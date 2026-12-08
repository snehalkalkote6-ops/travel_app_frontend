import { env } from '@/config/env';
import { handleMockRequest } from '../../mocks/handlers';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfterSec?: number;
  readonly payload?: unknown;

  constructor(
    message: string,
    status: number,
    code = 'API_ERROR',
    retryAfterSec?: number,
    payload?: unknown
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.retryAfterSec = retryAfterSec;
    this.payload = payload;
  }
}

export interface ApiClientAuthHooks {
  getAccessToken: () => string | null;
  refreshAccessToken: () => Promise<string | null>;
  onAuthFailure: () => Promise<void> | void;
}

let authHooks: ApiClientAuthHooks = {
  getAccessToken: () => null,
  refreshAccessToken: async () => null,
  onAuthFailure: () => {},
};

let pendingRefresh: Promise<string | null> | null = null;

export function configureApiAuth(hooks: ApiClientAuthHooks) {
  authHooks = hooks;
}

async function refreshOnce(): Promise<string | null> {
  if (!pendingRefresh) {
    pendingRefresh = Promise.resolve(authHooks.refreshAccessToken()).finally(() => {
      pendingRefresh = null;
    });
  }
  return pendingRefresh;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  body?: unknown;
  isFormData?: boolean;
  timeoutMs?: number;
  skipAuth?: boolean;
  headers?: Record<string, string>;
}

const DEFAULT_TIMEOUT_MS = 6000;

function isNetworkError(err: unknown): boolean {
  if (err instanceof ApiError) return false;
  if (err instanceof Error && err.name === 'AbortError') return false;
  return err instanceof TypeError || (err instanceof Error && /network|fetch|failed/i.test(err.message));
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      throw new ApiError('Request timed out', 408, 'TIMEOUT');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function executeWithSingleNetworkRetry(
  url: string,
  init: RequestInit,
  timeoutMs: number
): Promise<Response> {
  try {
    return await fetchWithTimeout(url, init, timeoutMs);
  } catch (err) {
    if (!isNetworkError(err)) {
      throw err;
    }
    return fetchWithTimeout(url, init, timeoutMs);
  }
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;

  if (env.USE_MOCK) {
    const mockRes = await handleMockRequest(method, path, options.body);
    if (mockRes.status >= 400) {
      throw new ApiError('Mock API error', mockRes.status, 'MOCK_ERROR', undefined, mockRes.body);
    }
    return mockRes.body as T;
  }

  const base = env.API_BASE_URL.replace(/\/$/, '');
  const url = `${base}${path.startsWith('/') ? path : `/${path}`}`;

  const buildHeaders = (tokenOverride?: string | null): Record<string, string> => {
    const headers: Record<string, string> = {
      ...(options.headers ?? {}),
    };
    if (!options.isFormData) {
      headers['Content-Type'] = 'application/json';
    }
    if (!options.skipAuth) {
      const token = tokenOverride ?? authHooks.getAccessToken();
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
    }
    return headers;
  };

  const makeInit = (tokenOverride?: string | null): RequestInit => ({
    method,
    headers: buildHeaders(tokenOverride),
    body:
      options.body === undefined
        ? undefined
        : options.isFormData
          ? (options.body as BodyInit)
          : JSON.stringify(options.body),
  });

  let response = await executeWithSingleNetworkRetry(url, makeInit(), timeoutMs);

  // Silent token refresh on 401
  if (response.status === 401 && !options.skipAuth) {
    const nextToken = await refreshOnce();
    if (!nextToken) {
      await authHooks.onAuthFailure();
      throw new ApiError('Session expired', 401, 'UNAUTHORIZED');
    }
    response = await executeWithSingleNetworkRetry(url, makeInit(nextToken), timeoutMs);
    if (response.status === 401) {
      await authHooks.onAuthFailure();
      throw new ApiError('Unauthorized', 401, 'UNAUTHORIZED');
    }
  }

  if (response.status === 429) {
    const retryAfterHeader = response.headers.get('Retry-After');
    const retryAfterSec = retryAfterHeader ? Number(retryAfterHeader) : undefined;
    throw new ApiError(
      'Too many requests. Please wait a moment.',
      429,
      'RATE_LIMITED',
      Number.isFinite(retryAfterSec) ? retryAfterSec : undefined
    );
  }

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!response.ok) {
    throw new ApiError(
      `Request failed with status ${response.status}`,
      response.status,
      response.status >= 500 ? 'SERVER_ERROR' : 'HTTP_ERROR',
      undefined,
      parsed
    );
  }

  return parsed as T;
}

