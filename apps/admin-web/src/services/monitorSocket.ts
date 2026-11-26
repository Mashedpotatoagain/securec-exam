/**
 * The live monitoring channel.
 *
 * Protocol (see docs/API_DOCUMENTATION.md): connect, send
 * `{"type":"auth","token":...}` first, receive `snapshot`, then deltas. The
 * token is never placed in the URL. After each token refresh `auth` is sent
 * again, because the server closes a socket whose token expired over a minute
 * ago. A lost connection is retried with exponential backoff; the page polls
 * REST in the meantime.
 */
import type { MonitorSocketMessage } from '@securec/shared-types';
import { backoffDelay, type BackoffOptions } from '../lib/backoff';

export type SocketStatus =
  /** First attempt in progress. */
  | 'connecting'
  /** Authenticated and receiving. */
  | 'live'
  /** Lost; waiting to retry. */
  | 'reconnecting'
  /** The server refused this user or origin. Retrying will not help. */
  | 'refused'
  /** Stopped by the page. */
  | 'closed';

export const CLOSE_UNAUTHENTICATED = 4401;
export const CLOSE_FORBIDDEN = 4403;
const PING_INTERVAL_MS = 25_000;
/** If the server sends nothing for this long (two missed pongs), treat the socket as dead. */
const SILENCE_LIMIT_MS = 60_000;

interface SocketLike {
  readyState: number;
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
  send(data: string): void;
  close(code?: number): void;
}

export interface MonitorSocketOptions {
  url: string;
  getToken: () => string | null;
  /** Obtain a fresh access token. Used when the server closes the socket as unauthenticated. */
  refreshToken: () => Promise<unknown>;
  /** Subscribe to token changes; returns an unsubscribe function. */
  onTokenChange: (listener: (token: string | null) => void) => () => void;
  onMessage: (message: MonitorSocketMessage) => void;
  onStatus: (status: SocketStatus) => void;
  createSocket?: (url: string) => SocketLike;
  backoff?: BackoffOptions;
  random?: () => number;
}

const OPEN = 1;

export class MonitorSocket {
  private socket: SocketLike | null = null;
  private status: SocketStatus = 'closed';
  private attempt = 0;
  private stopped = true;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private lastHeardAt = 0;
  private unsubscribeTokens: (() => void) | null = null;

  constructor(private readonly options: MonitorSocketOptions) {}

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.attempt = 0;
    this.unsubscribeTokens = this.options.onTokenChange((token) => {
      // Re-authenticate the open socket with the refreshed token.
      if (token && this.socket && this.socket.readyState === OPEN) this.sendAuth(token);
    });
    this.setStatus('connecting');
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    this.unsubscribeTokens?.();
    this.unsubscribeTokens = null;
    this.clearTimers();
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = socket.onerror = null;
      try {
        socket.close(1000);
      } catch {
        // Already closed.
      }
    }
    this.setStatus('closed');
  }

  /** Retry now instead of waiting for the backoff timer, for a "Reconnect" button. */
  reconnectNow(): void {
    if (this.stopped || this.status === 'live' || this.status === 'connecting') return;
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.attempt = 0;
    this.setStatus('connecting');
    this.connect();
  }

  private connect(): void {
    if (this.stopped) return;
    const create = this.options.createSocket ?? ((url: string) => new WebSocket(url) as unknown as SocketLike);
    let socket: SocketLike;
    try {
      socket = create(this.options.url);
    } catch {
      this.scheduleRetry();
      return;
    }
    this.socket = socket;

    socket.onopen = () => {
      const token = this.options.getToken();
      if (!token) {
        // No access token in memory: get one, then let the close handler retry.
        socket.close(1000);
        return;
      }
      this.lastHeardAt = Date.now();
      this.sendAuth(token);
      this.pingTimer = setInterval(() => this.keepAlive(), PING_INTERVAL_MS);
    };

    socket.onmessage = (event) => {
      this.lastHeardAt = Date.now();
      let message: MonitorSocketMessage;
      try {
        message = JSON.parse(String(event.data)) as MonitorSocketMessage;
      } catch {
        return;
      }
      if (!message || typeof message !== 'object' || typeof (message as { type?: unknown }).type !== 'string') return;
      if (message.type === 'snapshot') {
        this.attempt = 0;
        this.setStatus('live');
      }
      this.options.onMessage(message);
    };

    socket.onerror = () => {
      // The close event follows and carries the code; nothing to do here.
    };

    socket.onclose = (event) => {
      if (this.socket !== socket) return;
      this.socket = null;
      if (this.pingTimer) clearInterval(this.pingTimer);
      this.pingTimer = null;
      if (this.stopped) return;
      if (event.code === CLOSE_FORBIDDEN) {
        this.setStatus('refused');
        return;
      }
      if (event.code === CLOSE_UNAUTHENTICATED || !this.options.getToken()) {
        // The token lapsed. Get a new one before the next attempt; if that
        // fails the API client signs the user out and the page unmounts.
        this.setStatus('reconnecting');
        void this.options
          .refreshToken()
          .catch(() => undefined)
          .then(() => this.scheduleRetry());
        return;
      }
      this.scheduleRetry();
    };
  }

  private scheduleRetry(): void {
    if (this.stopped) return;
    this.attempt += 1;
    this.setStatus('reconnecting');
    const delay = backoffDelay(this.attempt, this.options.backoff, this.options.random);
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      this.connect();
    }, delay);
  }

  private keepAlive(): void {
    const socket = this.socket;
    if (!socket || socket.readyState !== OPEN) return;
    if (Date.now() - this.lastHeardAt > SILENCE_LIMIT_MS) {
      // Half-open connection: the browser has not noticed yet. Force the close path.
      try {
        socket.close(4000);
      } catch {
        // Ignore.
      }
      return;
    }
    this.sendJson({ type: 'ping' });
  }

  private sendAuth(token: string): void {
    this.sendJson({ type: 'auth', token });
  }

  private sendJson(value: unknown): void {
    try {
      this.socket?.send(JSON.stringify(value));
    } catch {
      // The close handler will deal with a broken socket.
    }
  }

  private clearTimers(): void {
    if (this.retryTimer) clearTimeout(this.retryTimer);
    if (this.pingTimer) clearInterval(this.pingTimer);
    this.retryTimer = null;
    this.pingTimer = null;
  }

  private setStatus(status: SocketStatus): void {
    if (this.status === status) return;
    this.status = status;
    this.options.onStatus(status);
  }
}
