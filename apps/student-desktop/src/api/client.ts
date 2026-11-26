/**
 * HTTP client for the examination server.
 *
 * Handles the response envelope, bearer authentication, a single shared token
 * refresh, and timeouts. A request that fails to reach the server raises
 * `ApiError` with status 0 and code `NETWORK_ERROR`, so callers can tell "the
 * server said no" from "the server could not be asked".
 */

import type { ApiErrorBody, TokenBundle } from '@securec/shared-types';

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details: unknown = null,
    public readonly retryAfterSeconds: number | null = null,
  ) {
    super(message);
    this.name = 'ApiError';
  }

  get isNetwork(): boolean {
    return this.status === 0;
  }
}

export interface ApiResult<T> {
  data: T;
  meta: Record<string, unknown>;
}

export interface RequestOptions {
  auth?: boolean;
  timeoutMs?: number;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

/** A random key for one renewal of the tokens. */
function newRetryKey(): string {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export class ApiClient {
  private tokens: TokenBundle | null = null;
  private refreshing: Promise<void> | null = null;
  /**
   * The key of the renewal in progress, kept until that renewal is answered.
   *
   * If the answer is lost on the way, the server has already replaced the refresh token and this
   * client still holds the old one. Sending the old one again would look like a copied token and
   * end the session, in the middle of an examination. The key tells the server that the repeat
   * comes from the client that made the first attempt.
   */
  private renewal: { token: string; key: string } | null = null;
  private readonly tokenListeners = new Set<(token: string | null) => void>();
  onSignedOut: (() => void) | null = null;

  constructor(
    public readonly origin: string,
    private readonly fetchImpl: FetchLike = (input, init) => fetch(input, init),
  ) {}

  get accessToken(): string | null {
    return this.tokens?.access_token ?? null;
  }

  get refreshToken(): string | null {
    return this.tokens?.refresh_token ?? null;
  }

  get user(): TokenBundle['user'] | null {
    return this.tokens?.user ?? null;
  }

  setTokens(tokens: TokenBundle | null): void {
    if (tokens?.refresh_token !== this.renewal?.token) this.renewal = null;
    this.tokens = tokens;
    for (const listener of this.tokenListeners) listener(tokens?.access_token ?? null);
  }

  onTokenChange(listener: (token: string | null) => void): () => void {
    this.tokenListeners.add(listener);
    return () => this.tokenListeners.delete(listener);
  }

  get<T>(path: string, options?: RequestOptions): Promise<ApiResult<T>> {
    return this.request<T>('GET', path, undefined, options);
  }

  post<T>(path: string, body?: unknown, options?: RequestOptions): Promise<ApiResult<T>> {
    return this.request<T>('POST', path, body ?? {}, options);
  }

  put<T>(path: string, body?: unknown, options?: RequestOptions): Promise<ApiResult<T>> {
    return this.request<T>('PUT', path, body ?? {}, options);
  }

  async request<T>(method: string, path: string, body?: unknown, options: RequestOptions = {}): Promise<ApiResult<T>> {
    const auth = options.auth ?? true;
    try {
      return await this.send<T>(method, path, body, auth, options.timeoutMs);
    } catch (error) {
      if (auth && error instanceof ApiError && error.status === 401 && error.code === 'TOKEN_EXPIRED' && this.tokens) {
        await this.refresh();
        return this.send<T>(method, path, body, auth, options.timeoutMs);
      }
      throw error;
    }
  }

  /** Exchange the refresh token. Concurrent callers share one exchange: the token is single-use. */
  refresh(): Promise<void> {
    if (this.refreshing) return this.refreshing;
    const current = this.tokens;
    if (!current) return Promise.reject(new ApiError(401, 'UNAUTHENTICATED', 'Not signed in'));
    if (this.renewal?.token !== current.refresh_token) this.renewal = { token: current.refresh_token, key: newRetryKey() };
    const renewal = this.renewal;
    this.refreshing = this.send<TokenBundle>('POST', '/auth/refresh', { refresh_token: renewal.token, retry_key: renewal.key }, false)
      .then((result) => {
        this.renewal = null;
        this.setTokens(result.data);
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError && !error.isNetwork) {
          // The session is over (expired, revoked or reused). The user must sign in again.
          this.setTokens(null);
          this.onSignedOut?.();
        }
        throw error;
      })
      .finally(() => {
        this.refreshing = null;
      });
    return this.refreshing;
  }

  private async send<T>(method: string, path: string, body: unknown, auth: boolean, timeoutMs = 15000): Promise<ApiResult<T>> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth && this.tokens) headers.Authorization = `Bearer ${this.tokens.access_token}`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    let response: Response;
    try {
      response = await this.fetchImpl(`${this.origin}/api/v1${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
      });
    } catch {
      throw new ApiError(0, 'NETWORK_ERROR', 'The examination server could not be reached.');
    } finally {
      clearTimeout(timer);
    }
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    if (!response.ok) {
      const error = (payload as ApiErrorBody | null)?.error;
      const retryAfter = Number(response.headers.get('Retry-After'));
      throw new ApiError(
        response.status,
        error?.code ?? 'HTTP_ERROR',
        error?.message ?? `The server answered with status ${response.status}.`,
        error?.details ?? null,
        Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
      );
    }
    const envelope = (payload ?? {}) as { data?: T; meta?: Record<string, unknown> };
    return { data: envelope.data as T, meta: envelope.meta ?? {} };
  }
}
