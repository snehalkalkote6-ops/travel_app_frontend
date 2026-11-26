import { ApiError, apiRequest, configureApiAuth } from '@/api/client';
import { env } from '@/config/env';

describe('apiRequest client behaviour', () => {
  const originalUseMock = env.USE_MOCK;
  const originalFetch = global.fetch;

  beforeEach(() => {
    env.USE_MOCK = false;
  });

  afterEach(() => {
    env.USE_MOCK = originalUseMock;
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it('attaches Bearer token and retries once on transient network error', async () => {
    configureApiAuth({
      getAccessToken: () => 'token_123',
      refreshAccessToken: async () => null,
      onAuthFailure: jest.fn(),
    });

    const fetchMock = jest
      .fn()
      .mockRejectedValueOnce(new TypeError('Network request failed'))
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        text: async () => JSON.stringify({ ok: true }),
      } as unknown as Response);

    global.fetch = fetchMock as unknown as typeof fetch;

    const result = await apiRequest<{ ok: boolean }>('/v1/config');
    expect(result.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer token_123');
  });

  it('performs silent token refresh on 401 and replays the request', async () => {
    const onAuthFailure = jest.fn();
    configureApiAuth({
      getAccessToken: () => 'expired_token',
      refreshAccessToken: async () => 'fresh_token',
      onAuthFailure,
    });

    const fetchMock = jest
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 401,
        headers: new Headers(),
        text: async () => '',
      } as unknown as Response)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        text: async () => JSON.stringify({ refreshed: true }),
      } as unknown as Response);

    global.fetch = fetchMock as unknown as typeof fetch;

    const result = await apiRequest<{ refreshed: boolean }>('/v1/me/preferences');
    expect(result.refreshed).toBe(true);
    expect(onAuthFailure).not.toHaveBeenCalled();
    const [, secondInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect((secondInit.headers as Record<string, string>).Authorization).toBe(
      'Bearer fresh_token'
    );
  });

  it('calls onAuthFailure and throws 401 when silent refresh fails', async () => {
    const onAuthFailure = jest.fn();
    configureApiAuth({
      getAccessToken: () => 'expired_token',
      refreshAccessToken: async () => null,
      onAuthFailure,
    });

    global.fetch = jest.fn().mockResolvedValueOnce({
      ok: false,
      status: 401,
      headers: new Headers(),
      text: async () => '',
    } as unknown as Response) as unknown as typeof fetch;

    await expect(apiRequest('/v1/me/preferences')).rejects.toMatchObject({
      status: 401,
      code: 'UNAUTHORIZED',
    });
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
  });

  it('throws RATE_LIMITED ApiError on 429', async () => {
    configureApiAuth({
      getAccessToken: () => 'token_123',
      refreshAccessToken: async () => null,
      onAuthFailure: jest.fn(),
    });

    global.fetch = jest.fn().mockResolvedValueOnce({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '15' }),
      text: async () => '',
    } as unknown as Response) as unknown as typeof fetch;

    await expect(apiRequest('/v1/plan', { method: 'POST', body: {} })).rejects.toMatchObject({
      name: 'ApiError',
      status: 429,
      code: 'RATE_LIMITED',
      retryAfterSec: 15,
    } satisfies Partial<ApiError>);
  });

  it('aborts and throws TIMEOUT when exceeding timeoutMs', async () => {
    configureApiAuth({
      getAccessToken: () => null,
      refreshAccessToken: async () => null,
      onAuthFailure: jest.fn(),
    });

    global.fetch = jest.fn((_url: string, init?: RequestInit) => {
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          const abortErr = new Error('Aborted');
          abortErr.name = 'AbortError';
          reject(abortErr);
        });
      });
    }) as unknown as typeof fetch;

    await expect(apiRequest('/v1/plan', { timeoutMs: 25 })).rejects.toMatchObject({
      status: 408,
      code: 'TIMEOUT',
    });
  });
});

