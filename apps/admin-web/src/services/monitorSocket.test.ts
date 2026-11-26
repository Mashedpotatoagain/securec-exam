import type { MonitorSocketMessage } from '@securec/shared-types';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CLOSE_FORBIDDEN, CLOSE_UNAUTHENTICATED, MonitorSocket, type SocketStatus } from './monitorSocket';

class FakeSocket {
  static instances: FakeSocket[] = [];
  readyState = 0;
  sent: unknown[] = [];
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;

  constructor(readonly url: string) {
    FakeSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(JSON.parse(data));
  }

  close(code = 1000): void {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code });
  }

  // ----- what the server would do -----
  open(): void {
    this.readyState = 1;
    this.onopen?.({});
  }

  receive(message: unknown): void {
    this.onmessage?.({ data: typeof message === 'string' ? message : JSON.stringify(message) });
  }

  drop(code = 1006): void {
    this.readyState = 3;
    this.onclose?.({ code });
  }
}

const SNAPSHOT = { type: 'snapshot', exam_status: 'ACTIVE', items: [], counts: {}, server_time: '2026-03-01T09:00:00Z' };

function harness(initialToken: string | null = 'access-1') {
  let token = initialToken;
  const tokenListeners = new Set<(value: string | null) => void>();
  const statuses: SocketStatus[] = [];
  const messages: MonitorSocketMessage[] = [];
  const refreshToken = vi.fn(async () => {
    token = 'access-2';
  });
  const socket = new MonitorSocket({
    url: 'ws://api.test/api/v1/ws/monitor/e1',
    getToken: () => token,
    refreshToken,
    onTokenChange: (listener) => {
      tokenListeners.add(listener);
      return () => tokenListeners.delete(listener);
    },
    onMessage: (message) => messages.push(message),
    onStatus: (status) => statuses.push(status),
    createSocket: (url) => new FakeSocket(url),
    backoff: { jitter: 0 },
  });
  const setToken = (value: string | null) => {
    token = value;
    for (const listener of [...tokenListeners]) listener(value);
  };
  return { socket, statuses, messages, refreshToken, setToken, tokenListeners };
}

const latest = () => FakeSocket.instances[FakeSocket.instances.length - 1]!;

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.instances = [];
});

afterEach(() => {
  vi.useRealTimers();
});

describe('handshake', () => {
  it('sends the token as the first message, never in the URL', () => {
    const { socket, statuses } = harness();
    socket.start();
    expect(statuses).toEqual(['connecting']);
    expect(latest().url).toBe('ws://api.test/api/v1/ws/monitor/e1');
    expect(latest().url).not.toContain('access-1');
    expect(latest().sent).toEqual([]);

    latest().open();
    expect(latest().sent).toEqual([{ type: 'auth', token: 'access-1' }]);
    // Not live until the server has accepted the token and sent the snapshot.
    expect(statuses).toEqual(['connecting']);
  });

  it('becomes live on the snapshot and forwards every message', () => {
    const { socket, statuses, messages } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);
    latest().receive({ type: 'sessions', items: [] });
    latest().receive({ type: 'exam', status: 'PAUSED' });
    expect(statuses).toEqual(['connecting', 'live']);
    expect(messages.map((message) => message.type)).toEqual(['snapshot', 'sessions', 'exam']);
  });

  it('ignores frames that are not JSON objects with a type', () => {
    const { socket, messages } = harness();
    socket.start();
    latest().open();
    latest().receive('not json');
    latest().receive('"text"');
    latest().receive({ no_type: true });
    expect(messages).toEqual([]);
  });

  it('re-sends auth on the open socket after every token refresh', () => {
    const { socket, setToken } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);
    setToken('access-2');
    setToken('access-3');
    expect(latest().sent).toEqual([
      { type: 'auth', token: 'access-1' },
      { type: 'auth', token: 'access-2' },
      { type: 'auth', token: 'access-3' },
    ]);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it('sends pings to keep the connection open', () => {
    const { socket } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);
    vi.advanceTimersByTime(25_000);
    expect(latest().sent).toContainEqual({ type: 'ping' });
  });
});

describe('reconnecting', () => {
  it('retries with exponential backoff and resets after a successful snapshot', () => {
    const { socket, statuses } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);

    latest().drop();
    expect(statuses[statuses.length - 1]).toBe('reconnecting');
    vi.advanceTimersByTime(999);
    expect(FakeSocket.instances).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(FakeSocket.instances).toHaveLength(2);

    latest().drop(); // second failure: wait two seconds
    vi.advanceTimersByTime(1999);
    expect(FakeSocket.instances).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect(FakeSocket.instances).toHaveLength(3);

    latest().drop(); // third failure: four seconds
    vi.advanceTimersByTime(4000);
    expect(FakeSocket.instances).toHaveLength(4);

    latest().open();
    latest().receive(SNAPSHOT);
    expect(statuses[statuses.length - 1]).toBe('live');

    latest().drop(); // the counter was reset: back to one second
    vi.advanceTimersByTime(1000);
    expect(FakeSocket.instances).toHaveLength(5);
  });

  it('refreshes the token before retrying when the server says it is not authenticated', async () => {
    const { socket, refreshToken } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);

    latest().drop(CLOSE_UNAUTHENTICATED);
    expect(refreshToken).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1000);
    expect(FakeSocket.instances).toHaveLength(2);
    latest().open();
    expect(latest().sent).toEqual([{ type: 'auth', token: 'access-2' }]);
  });

  it('does not retry when the server forbids the connection', () => {
    const { socket, statuses } = harness();
    socket.start();
    latest().open();
    latest().drop(CLOSE_FORBIDDEN);
    expect(statuses[statuses.length - 1]).toBe('refused');
    vi.advanceTimersByTime(120_000);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it('reconnects at once on request', () => {
    const { socket } = harness();
    socket.start();
    latest().open();
    latest().drop();
    socket.reconnectNow();
    expect(FakeSocket.instances).toHaveLength(2);
    // The pending timer was cancelled, so no third socket appears.
    vi.advanceTimersByTime(5000);
    expect(FakeSocket.instances).toHaveLength(2);
  });

  it('closes a connection that has gone silent', () => {
    const { socket, statuses } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);
    // No pong or any other frame arrives for over a minute.
    vi.advanceTimersByTime(75_000);
    expect(statuses[statuses.length - 1]).toBe('reconnecting');
  });
});

describe('stopping', () => {
  it('closes the socket, stops listening for tokens and never reconnects', () => {
    const { socket, statuses, setToken, tokenListeners } = harness();
    socket.start();
    latest().open();
    latest().receive(SNAPSHOT);
    const first = latest();

    socket.stop();
    expect(first.readyState).toBe(3);
    expect(statuses[statuses.length - 1]).toBe('closed');
    expect(tokenListeners.size).toBe(0);

    setToken('access-9');
    vi.advanceTimersByTime(120_000);
    expect(FakeSocket.instances).toHaveLength(1);
    expect(first.sent).toEqual([{ type: 'auth', token: 'access-1' }]);
  });

  it('cancels a pending retry', () => {
    const { socket } = harness();
    socket.start();
    latest().open();
    latest().drop();
    socket.stop();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it('waits for a token before authenticating when none is in memory', async () => {
    const { socket, refreshToken } = harness(null);
    socket.start();
    latest().open();
    // Nothing was sent on the first socket; it was closed and a refresh requested.
    expect(FakeSocket.instances[0]!.sent).toEqual([]);
    expect(refreshToken).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1000);
    latest().open();
    expect(latest().sent).toEqual([{ type: 'auth', token: 'access-2' }]);
  });
});
