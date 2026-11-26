/**
 * The one place that talks HTTP to the backend.
 *
 * - Unwraps the `{data, meta}` envelope and turns `{error}` into `ApiError`.
 * - Sends the bearer token, and on `401 TOKEN_EXPIRED` refreshes and retries once.
 * - Shares a single in-flight refresh between concurrent requests. Refresh
 *   tokens are single-use: a second refresh with the old token would make the
 *   server revoke the whole session.
 * - Signs the user out when the refresh token is refused.
 */
import type { TokenBundle } from '@securec/shared-types';
import { fileNameFromDisposition } from '../lib/download';
import type { TokenStore } from './tokenStore';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;

  constructor(status: number, code: string, message: string, details: unknown = null, requestId: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

export function isApiError(error: unknown, code?: string): error is ApiError {
  return error instanceof ApiError && (code === undefined || error.code === code);
}

/** Text that is safe to show for any thrown value. Server messages are written for people. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.name === 'AbortError') return 'The request was cancelled.';
  return 'Something went wrong. Please try again.';
}

export type QueryValue = string | number | boolean | null | undefined;
export type Query = Record<string, QueryValue>;

export interface RequestOptions {
  query?: Query;
  body?: unknown;
  form?: FormData;
  signal?: AbortSignal;
  /** False for the sign-in endpoints, which take no bearer token. */
  auth?: boolean;
  /** Error statuses whose body is still a normal `{data}` envelope (the readiness probe answers 503). */
  allowStatus?: readonly number[];
}

export interface Envelope<T> {
  data: T;
  meta: Record<string, unknown>;
}

export interface Download {
  blob: Blob;
  fileName: string | null;
}

export interface ApiClientOptions {
  /** Base including the version prefix, for example `http://127.0.0.1:8000/api/v1`. */
  baseUrl: string;
  tokens: TokenStore;
  fetchImpl?: typeof fetch;
  /** Called once when the session cannot continue and the user must sign in again. */
  onSignedOut?: (reason: ApiError) => void;
  /** Called with every new token bundle obtained by a refresh. */
  onRefreshed?: (bundle: TokenBundle) => void;
}

/** A 401 with one of these codes means the session is over; anything else is about the request itself. */
const SESSION_ENDED_CODES = new Set(['REFRESH_INVALID', 'REFRESH_REUSED', 'TOKEN_INVALID', 'ACCOUNT_DISABLED', 'UNAUTHENTICATED']);

export function buildQuery(query: Query | undefined): string {
  if (!query) return '';
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : '';
}

/** A random key for one renewal of the tokens. */
function newRetryKey(): string {
  const bytes = new Uint8Array(24);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly tokens: TokenStore;
  private readonly fetchImpl: typeof fetch;
  private readonly onSignedOut?: (reason: ApiError) => void;
  private readonly onRefreshed?: (bundle: TokenBundle) => void;
  private refreshing: Promise<TokenBundle> | null = null;
  /**
   * The key of the renewal in progress, kept until that renewal is answered. If the answer is
   * lost on the way the server has already replaced the refresh token; the key tells it that the
   * repeat comes from this client and is not a copied token, which would end the session.
   */
  private renewal: { token: string; key: string } | null = null;

  constructor(options: ApiClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, '');
    this.tokens = options.tokens;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.onSignedOut = options.onSignedOut;
    this.onRefreshed = options.onRefreshed;
  }

  // ----- JSON requests ------------------------------------------------------

  async get<T>(path: string, query?: Query, signal?: AbortSignal): Promise<T> {
    return (await this.request<T>('GET', path, { query, signal })).data;
  }

  /** For paginated lists: the items and the `meta` that carries `page`, `page_size` and `total`. */
  getEnvelope<T>(path: string, query?: Query, signal?: AbortSignal): Promise<Envelope<T>> {
    return this.request<T>('GET', path, { query, signal });
  }

  async post<T>(path: string, body?: unknown, options: Omit<RequestOptions, 'body'> = {}): Promise<T> {
    return (await this.request<T>('POST', path, { ...options, body })).data;
  }

  postEnvelope<T>(path: string, body?: unknown): Promise<Envelope<T>> {
    return this.request<T>('POST', path, { body });
  }

  async put<T>(path: string, body?: unknown): Promise<T> {
    return (await this.request<T>('PUT', path, { body })).data;
  }

  async patch<T>(path: string, body?: unknown): Promise<T> {
    return (await this.request<T>('PATCH', path, { body })).data;
  }

  async delete<T>(path: string): Promise<T> {
    return (await this.request<T>('DELETE', path)).data;
  }

  async upload<T>(path: string, file: File, field = 'file'): Promise<T> {
    const form = new FormData();
    form.append(field, file, file.name);
    return (await this.request<T>('POST', path, { form })).data;
  }

  async request<T>(method: string, path: string, options: RequestOptions = {}): Promise<Envelope<T>> {
    const response = await this.send(method, path, options);
    const payload = await readJson(response);
    if (!response.ok && !options.allowStatus?.includes(response.status)) throw toApiError(response, payload);
    if (payload && typeof payload === 'object' && 'data' in payload) {
      const { data, meta } = payload as { data: T; meta?: Record<string, unknown> };
      return { data, meta: meta ?? {} };
    }
    if (response.status === 204 || payload === null) return { data: undefined as T, meta: {} };
    throw new ApiError(response.status, 'BAD_RESPONSE', 'The server sent a response this portal does not understand.');
  }

  // ----- binary downloads ---------------------------------------------------

  /** Fetch a file with the bearer header. The caller saves it through an object URL. */
  async download(path: string, query?: Query, signal?: AbortSignal): Promise<Download> {
    const response = await this.send('GET', path, { query, signal });
    if (!response.ok) throw toApiError(response, await readJson(response));
    return {
      blob: await response.blob(),
      fileName: fileNameFromDisposition(response.headers.get('Content-Disposition')),
    };
  }

  // ----- tokens -------------------------------------------------------------

  /**
   * Exchange the refresh token for a new pair. Every caller that arrives while
   * a refresh is under way receives the same promise.
   */
  refresh(): Promise<TokenBundle> {
    if (!this.refreshing) {
      this.refreshing = this.performRefresh().finally(() => {
        this.refreshing = null;
      });
    }
    return this.refreshing;
  }

  private async performRefresh(): Promise<TokenBundle> {
    const refreshToken = this.tokens.getRefreshToken();
    if (!refreshToken) {
      const error = new ApiError(401, 'REFRESH_INVALID', 'Your session has ended. Please sign in again.');
      this.endSession(error);
      throw error;
    }
    try {
      if (this.renewal?.token !== refreshToken) this.renewal = { token: refreshToken, key: newRetryKey() };
      const response = await this.fetchOnce('POST', '/auth/refresh', { body: { refresh_token: refreshToken, retry_key: this.renewal.key } }, null);
      const payload = await readJson(response);
      if (!response.ok) throw toApiError(response, payload);
      const bundle = (payload as { data: TokenBundle }).data;
      this.renewal = null;
      this.tokens.set(bundle);
      this.onRefreshed?.(bundle);
      return bundle;
    } catch (error) {
      // A refused refresh token ends the session. A network failure does not:
      // the token is still good and the next request can try again.
      if (error instanceof ApiError && error.status === 401) this.endSession(error);
      throw error;
    }
  }

  private endSession(reason: ApiError): void {
    this.tokens.clear();
    this.onSignedOut?.(reason);
  }

  // ----- transport ----------------------------------------------------------

  private async send(method: string, path: string, options: RequestOptions): Promise<Response> {
    const authenticated = options.auth !== false;
    if (!authenticated) return this.fetchOnce(method, path, options, null);

    // After a reload the access token is gone but the refresh token remains.
    if (!this.tokens.getAccessToken() && this.tokens.getRefreshToken()) await this.refresh();

    const usedToken = this.tokens.getAccessToken();
    const response = await this.fetchOnce(method, path, options, usedToken);
    if (response.status !== 401) return response;

    const code = await peekErrorCode(response);
    if (code === 'TOKEN_EXPIRED') {
      // Another request may have refreshed while this one was in flight: then
      // the token in the store is already newer and a retry is all it takes.
      if (this.tokens.getAccessToken() === usedToken) await this.refresh();
      return this.fetchOnce(method, path, options, this.tokens.getAccessToken());
    }
    if (code && SESSION_ENDED_CODES.has(code)) {
      const error = toApiError(response, await readJson(response.clone()));
      this.endSession(error);
    }
    return response;
  }

  private async fetchOnce(method: string, path: string, options: RequestOptions, token: string | null): Promise<Response> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    let body: BodyInit | undefined;
    if (options.form) {
      body = options.form; // the browser sets the multipart boundary
    } else if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(options.body);
    }
    if (token) headers.Authorization = `Bearer ${token}`;
    try {
      return await this.fetchImpl(`${this.baseUrl}${path}${buildQuery(options.query)}`, {
        method,
        headers,
        body,
        signal: options.signal,
        credentials: 'omit',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
      });
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') throw error;
      throw new ApiError(0, 'NETWORK_ERROR', 'The server could not be reached. Check your connection and try again.');
    }
  }
}

async function readJson(response: Response): Promise<unknown> {
  if (response.status === 204) return null;
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

async function peekErrorCode(response: Response): Promise<string | null> {
  const payload = await readJson(response.clone());
  const code = (payload as { error?: { code?: unknown } } | null | undefined)?.error?.code;
  return typeof code === 'string' ? code : null;
}

function toApiError(response: Response, payload: unknown): ApiError {
  const error = (payload as { error?: Record<string, unknown> } | null | undefined)?.error;
  if (error && typeof error === 'object' && typeof error.code === 'string') {
    const message = typeof error.message === 'string' && error.message ? error.message : 'The request failed.';
    const requestId = typeof error.request_id === 'string' ? error.request_id : response.headers.get('X-Request-ID');
    return new ApiError(response.status, error.code, message, error.details ?? null, requestId);
  }
  const message =
    response.status >= 500
      ? 'The server is not available right now. Please try again shortly.'
      : `The request failed (HTTP ${response.status}).`;
  return new ApiError(response.status, 'HTTP_ERROR', message, null, response.headers.get('X-Request-ID'));
}
