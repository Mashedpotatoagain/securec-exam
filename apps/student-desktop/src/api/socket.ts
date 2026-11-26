/**
 * The student's WebSocket channel.
 *
 * It is a convenience, not a dependency: everything it delivers is also
 * returned by the heartbeat, so the client converges without it. Reconnects use
 * exponential backoff with jitter.
 */

import type { SessionSocketMessage } from '@securec/shared-types';
import { backoffDelay } from '@securec/shared-validation';

export interface SocketLike {
  readyState: number;
  send(data: string): void;
  close(): void;
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  onerror: ((event: Event) => void) | null;
}

export interface SocketOptions {
  url: string;
  token: () => string | null;
  onMessage: (message: SessionSocketMessage) => void;
  onStatus?: (connected: boolean) => void;
  create?: (url: string) => SocketLike;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export class SessionSocket {
  private socket: SocketLike | null = null;
  private attempts = 0;
  private stopped = false;
  private retryTimer: unknown = null;

  constructor(private readonly options: SocketOptions) {}

  start(): void {
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    if (this.retryTimer !== null) (this.options.clearTimer ?? clearTimeout)(this.retryTimer as never);
    this.retryTimer = null;
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onclose = null;
      socket.onmessage = null;
      try {
        socket.close();
      } catch {
        /* already closed */
      }
    }
    this.options.onStatus?.(false);
  }

  /** Send the current token again; call after every refresh. */
  reauthenticate(): void {
    const token = this.options.token();
    if (token && this.socket?.readyState === 1) this.socket.send(JSON.stringify({ type: 'auth', token }));
  }

  private connect(): void {
    if (this.stopped) return;
    const token = this.options.token();
    if (!token) {
      this.scheduleRetry();
      return;
    }
    let socket: SocketLike;
    try {
      socket = (this.options.create ?? ((url) => new WebSocket(url) as unknown as SocketLike))(this.options.url);
    } catch {
      this.scheduleRetry();
      return;
    }
    this.socket = socket;
    socket.onopen = () => {
      // The token travels in the first message, never in the URL.
      socket.send(JSON.stringify({ type: 'auth', token: this.options.token() ?? token }));
    };
    socket.onmessage = (event) => {
      let message: SessionSocketMessage;
      try {
        message = JSON.parse(String(event.data)) as SessionSocketMessage;
      } catch {
        return;
      }
      if (message.type === 'ready') {
        this.attempts = 0;
        this.options.onStatus?.(true);
      }
      this.options.onMessage(message);
    };
    socket.onclose = () => {
      if (this.socket === socket) this.socket = null;
      this.options.onStatus?.(false);
      this.scheduleRetry();
    };
    socket.onerror = () => undefined;
  }

  private scheduleRetry(): void {
    if (this.stopped) return;
    const delay = backoffDelay(this.attempts);
    this.attempts += 1;
    this.retryTimer = (this.options.setTimer ?? setTimeout)(() => this.connect(), delay);
  }
}

export function socketUrl(origin: string, sessionId: string): string {
  return `${origin.replace(/^http/, 'ws')}/api/v1/ws/session/${sessionId}`;
}
