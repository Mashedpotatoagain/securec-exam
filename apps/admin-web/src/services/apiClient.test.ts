import type { TokenBundle } from '@securec/shared-types';
import { describe, expect, it, vi } from 'vitest';
import { ApiClient, ApiError, buildQuery, errorMessage } from './apiClient';
import { TokenStore } from './tokenStore';

const BASE = 'http://api.test/api/v1';

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
}

function failure(status: number, code: string, message = 'Something failed', details: unknown = null): Response {
  return json(status, { error: { code, message, details, request_id: 'req-123' } });
}

function bundle(access: string, refresh: string): TokenBundle {
  return {
    access_token: access,
    token_type: 'Bearer',
    expires_in: 900,
    access_expires_at: '2030-01-01T00:15:00Z',
    refresh_token: refresh,
    user: {
      id: 'u1',
      email: 'instructor@college.edu',
      full_name: 'Ivan Instructor',
      roles: ['instructor'],
      is_active: true,
      auth_provider: 'local',
      must_change_password: false,
      last_login_at: null,
      profile: null,
    },
  };
}

function memoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => void map.set(key, String(value)),
    removeItem: (key) => void map.delete(key),
    clear: () => map.clear(),
    key: (index) => [...map.keys()][index] ?? null,
    get length() {
      return map.size;
    },
  };
}

interface Call {
  method: string;
  path: string;
  search: string;
  authorization: string | null;
  contentType: string | null;
  body: unknown;
}

type Handler = (call: Call) => Response | Promise<Response>;

function setup(handler: Handler, signedIn = true) {
  const storage = memoryStorage();
  const tokens = new TokenStore(storage);
  if (signedIn) tokens.set(bundle('access-1', 'refresh-1'));
  const calls: Call[] = [];
  const onSignedOut = vi.fn();
  const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const call: Call = {
      method: init?.method ?? 'GET',
      path: url.pathname.replace('/api/v1', ''),
      search: url.search,
      authorization: headers.Authorization ?? null,
      contentType: headers['Content-Type'] ?? null,
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : (init?.body ?? null),
    };
    calls.push(call);
    return handler(call);
  }) as unknown as typeof fetch;
  const client = new ApiClient({ baseUrl: BASE, tokens, fetchImpl, onSignedOut });
  const to = (path: string) => calls.filter((call) => call.path === path);
  return { client, tokens, storage, calls, to, onSignedOut };
}

/** A server whose only valid access token changes when the refresh endpoint is called. */
function rotatingServer(options: { refreshGate?: Promise<void>; refreshResponse?: () => Response } = {}) {
  let valid = 'access-2';
  let issued = 1;
  const handler: Handler = async (call) => {
    if (call.path === '/auth/refresh') {
      if (options.refreshGate) await options.refreshGate;
      if (options.refreshResponse) return options.refreshResponse();
      issued += 1;
      valid = `access-${issued}`;
      return json(200, { data: bundle(valid, `refresh-${issued}`) });
    }
    if (call.authorization !== `Bearer ${valid}`) return failure(401, 'TOKEN_EXPIRED', 'The access token has expired');
    return json(200, { data: { path: call.path } });
  };
  return handler;
}

describe('envelope handling', () => {
  it('returns the data of a success envelope and sends the bearer token', async () => {
    const { client, calls } = setup(() => json(200, { data: { id: 'e1' }, meta: { total: 3 } }));
    await expect(client.get('/exams/e1')).resolves.toEqual({ id: 'e1' });
    expect(calls[0]?.authorization).toBe('Bearer access-1');
    expect(calls[0]?.method).toBe('GET');
  });

  it('exposes meta for paginated lists and defaults it to an empty object', async () => {
    const withMeta = setup(() => json(200, { data: [1, 2], meta: { page: 2, page_size: 2, total: 9 } }));
    await expect(withMeta.client.getEnvelope('/users')).resolves.toEqual({ data: [1, 2], meta: { page: 2, page_size: 2, total: 9 } });
    const withoutMeta = setup(() => json(200, { data: [] }));
    await expect(withoutMeta.client.getEnvelope('/users')).resolves.toEqual({ data: [], meta: {} });
  });

  it('turns an error envelope into an ApiError carrying code, message, details and request id', async () => {
    const { client } = setup(() => failure(422, 'POLICY_INVALID', 'The policy is not valid', ['heartbeat_warning_s must be less than heartbeat_disconnect_s']));
    const error = await client.put('/exams/e1/policy', {}).catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 422,
      code: 'POLICY_INVALID',
      message: 'The policy is not valid',
      details: ['heartbeat_warning_s must be less than heartbeat_disconnect_s'],
      requestId: 'req-123',
    });
    expect(errorMessage(error)).toBe('The policy is not valid');
  });

  it('reports a non-JSON failure without leaking the body', async () => {
    const { client } = setup(() => new Response('<html>Bad gateway</html>', { status: 502 }));
    const error = (await client.get('/exams').catch((reason: unknown) => reason)) as ApiError;
    expect(error.code).toBe('HTTP_ERROR');
    expect(error.status).toBe(502);
    expect(error.message).not.toContain('html');
  });

  it('reports an unreachable server as a network error', async () => {
    const { client } = setup(() => {
      throw new TypeError('Failed to fetch');
    });
    await expect(client.get('/exams')).rejects.toMatchObject({ status: 0, code: 'NETWORK_ERROR' });
  });

  it('sends JSON bodies with a content type and omits it for uploads', async () => {
    const { client, calls } = setup(() => json(200, { data: {} }));
    await client.post('/exams', { name: 'Midterm' });
    await client.upload('/exams/e1/roster/preview', new File(['roll_number,name,email\n'], 'roster.csv', { type: 'text/csv' }));
    expect(calls[0]).toMatchObject({ method: 'POST', contentType: 'application/json', body: { name: 'Midterm' } });
    expect(calls[1]?.contentType).toBeNull();
    expect(calls[1]?.body).toBeInstanceOf(FormData);
  });

  it('does not send a token to the sign-in endpoints', async () => {
    const { client, calls } = setup(() => json(200, { data: bundle('a', 'r') }));
    await client.post('/auth/login', { email: 'a@b.edu', password: 'x' }, { auth: false });
    expect(calls[0]?.authorization).toBeNull();
  });

  it('builds query strings without empty values', () => {
    expect(buildQuery({ q: 'ann', group_id: '', page: 2, open_only: false, missing: undefined, none: null })).toBe('?q=ann&page=2&open_only=false');
    expect(buildQuery({})).toBe('');
    expect(buildQuery(undefined)).toBe('');
  });
});

describe('token refresh', () => {
  it('refreshes once on TOKEN_EXPIRED and retries the request with the new token', async () => {
    const { client, tokens, to, storage } = setup(rotatingServer());
    await expect(client.get('/exams')).resolves.toEqual({ path: '/exams' });
    expect(to('/auth/refresh')).toHaveLength(1);
    expect(to('/auth/refresh')[0]?.body).toEqual({ refresh_token: 'refresh-1', retry_key: expect.stringMatching(/^[0-9a-f]{48}$/) });
    expect(to('/exams').map((call) => call.authorization)).toEqual(['Bearer access-1', 'Bearer access-2']);
    expect(tokens.getAccessToken()).toBe('access-2');
    expect(storage.getItem('securec.admin.refresh')).toBe('refresh-2');
  });

  it('shares one refresh between concurrent requests that all get 401', async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { client, to } = setup(rotatingServer({ refreshGate: gate }));

    const requests = [client.get('/exams'), client.get('/courses'), client.get('/users'), client.get('/settings'), client.post('/exams/e1/start')];
    // Let every request receive its 401 and reach the refresh before the refresh completes.
    await vi.waitFor(() => expect(to('/auth/refresh')).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 10));
    release();

    await expect(Promise.all(requests)).resolves.toEqual([
      { path: '/exams' },
      { path: '/courses' },
      { path: '/users' },
      { path: '/settings' },
      { path: '/exams/e1/start' },
    ]);
    // Exactly one refresh, made with the original single-use token.
    expect(to('/auth/refresh')).toHaveLength(1);
    expect(to('/auth/refresh')[0]?.body).toEqual({ refresh_token: 'refresh-1', retry_key: expect.stringMatching(/^[0-9a-f]{48}$/) });
  });

  it('does not refresh again for a 401 that arrives after another request already refreshed', async () => {
    let releaseSlow: () => void = () => undefined;
    const slowGate = new Promise<void>((resolve) => {
      releaseSlow = resolve;
    });
    const server = rotatingServer();
    const { client, to } = setup(async (call) => {
      // The first /slow request is answered (with 401) only after the refresh has finished.
      if (call.path === '/slow' && call.authorization === 'Bearer access-1') await slowGate;
      return server(call);
    });

    const slow = client.get('/slow');
    await client.get('/fast');
    expect(to('/auth/refresh')).toHaveLength(1);
    releaseSlow();
    await expect(slow).resolves.toEqual({ path: '/slow' });
    expect(to('/auth/refresh')).toHaveLength(1);
  });

  it('refreshes before the first request after a reload, when only the refresh token is left', async () => {
    const storage = memoryStorage();
    storage.setItem('securec.admin.refresh', 'refresh-1');
    const tokens = new TokenStore(storage);
    const calls: string[] = [];
    const server = rotatingServer();
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const path = url.pathname.replace('/api/v1', '');
      calls.push(path);
      return server({ method: init?.method ?? 'GET', path, search: '', authorization: headers.Authorization ?? null, contentType: null, body: null });
    }) as typeof fetch;
    const client = new ApiClient({ baseUrl: BASE, tokens, fetchImpl });

    await expect(client.get('/auth/me')).resolves.toEqual({ path: '/auth/me' });
    expect(calls).toEqual(['/auth/refresh', '/auth/me']);
  });

  it.each(['REFRESH_INVALID', 'REFRESH_REUSED'])('signs out when the refresh is refused with %s', async (code) => {
    const { client, tokens, storage, onSignedOut, to } = setup(
      rotatingServer({ refreshResponse: () => failure(401, code, 'Please sign in again.') }),
    );
    await expect(Promise.all([client.get('/exams'), client.get('/courses')])).rejects.toMatchObject({ status: 401, code });
    expect(to('/auth/refresh')).toHaveLength(1);
    expect(onSignedOut).toHaveBeenCalledTimes(1);
    expect(onSignedOut.mock.calls[0]?.[0]).toMatchObject({ code, message: 'Please sign in again.' });
    expect(tokens.getAccessToken()).toBeNull();
    expect(tokens.getRefreshToken()).toBeNull();
    expect(storage.getItem('securec.admin.refresh')).toBeNull();
  });

  it('keeps the session when the refresh fails only because the network is down', async () => {
    const { client, tokens, onSignedOut } = setup(async (call) => {
      if (call.path === '/auth/refresh') throw new TypeError('Failed to fetch');
      return failure(401, 'TOKEN_EXPIRED');
    });
    await expect(client.get('/exams')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
    expect(onSignedOut).not.toHaveBeenCalled();
    expect(tokens.getRefreshToken()).toBe('refresh-1');
  });

  it('repeats a renewal whose answer was lost with the same key, and uses a new key for the next renewal', async () => {
    // The server may have replaced the refresh token although its answer never arrived. The key
    // lets it tell this client's repeat from a copied token, which would end the session.
    const server = rotatingServer();
    let lost = true;
    const { client, to, tokens } = setup(async (call) => {
      if (call.path === '/auth/refresh' && lost) {
        lost = false;
        throw new TypeError('Failed to fetch');
      }
      return server(call);
    });
    await expect(client.get('/exams')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
    await expect(client.get('/exams')).resolves.toEqual({ path: '/exams' });
    const renewals = to('/auth/refresh').map((call) => call.body as { refresh_token: string; retry_key: string });
    expect(renewals).toHaveLength(2);
    expect(renewals[1]).toEqual(renewals[0]);
    expect(tokens.getRefreshToken()).toBe('refresh-2');

    await client.refresh();
    const next = to('/auth/refresh')[2]?.body as { refresh_token: string; retry_key: string };
    expect(next.refresh_token).toBe('refresh-2');
    expect(next.retry_key).not.toBe(renewals[0]?.retry_key);
  });

  it('does not sign out for a 401 about the request itself, such as a wrong current password', async () => {
    const { client, tokens, onSignedOut, to } = setup(() => failure(401, 'INVALID_CREDENTIALS', 'The current password is incorrect'));
    await expect(client.post('/auth/change-password', { current_password: 'x', new_password: 'y' })).rejects.toMatchObject({
      code: 'INVALID_CREDENTIALS',
    });
    expect(to('/auth/refresh')).toHaveLength(0);
    expect(onSignedOut).not.toHaveBeenCalled();
    expect(tokens.getAccessToken()).toBe('access-1');
  });

  it('signs out when the account is disabled', async () => {
    const { client, tokens, onSignedOut } = setup(() => failure(401, 'ACCOUNT_DISABLED', 'This account is not active'));
    await expect(client.get('/exams')).rejects.toMatchObject({ code: 'ACCOUNT_DISABLED' });
    expect(onSignedOut).toHaveBeenCalledTimes(1);
    expect(tokens.getRefreshToken()).toBeNull();
  });
});

describe('downloads', () => {
  it('fetches a file with the bearer header, never a token in the URL, and reads its name', async () => {
    const { client, calls } = setup(
      () =>
        new Response('PK-zip-bytes', {
          status: 200,
          headers: { 'Content-Type': 'application/zip', 'Content-Disposition': 'attachment; filename="CS101_Midterm_all.zip"' },
        }),
    );
    const file = await client.download('/exports/exams/e1/zip', { group_id: 'g1' });
    expect(file.fileName).toBe('CS101_Midterm_all.zip');
    expect(await file.blob.text()).toBe('PK-zip-bytes');
    expect(calls[0]?.authorization).toBe('Bearer access-1');
    expect(calls[0]?.search).toBe('?group_id=g1');
    expect(calls[0]?.search).not.toContain('access-1');
  });

  it('turns a failed download into an ApiError', async () => {
    const { client } = setup(() => failure(404, 'NOT_FOUND', 'Submissions was not found'));
    await expect(client.download('/exports/exams/e1/zip')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' });
  });
});
