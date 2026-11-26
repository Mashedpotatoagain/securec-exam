import { describe, expect, it, vi } from 'vitest';
import { apiUrl, resolveApiBaseUrl, socketUrl } from './config';
import { REFRESH_TOKEN_KEY, TokenStore } from './tokenStore';

function memoryStorage() {
  const map = new Map<string, string>();
  return {
    map,
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => void map.set(key, value),
    removeItem: (key: string) => void map.delete(key),
  };
}

const TOKENS = { access_token: 'access-1', refresh_token: 'refresh-1', access_expires_at: '2030-01-01T00:15:00Z' };

describe('TokenStore', () => {
  it('keeps the access token in memory only and the refresh token in the given storage', () => {
    const storage = memoryStorage();
    const store = new TokenStore(storage);
    store.set(TOKENS);
    expect(store.getAccessToken()).toBe('access-1');
    expect(store.getRefreshToken()).toBe('refresh-1');
    expect([...storage.map.entries()]).toEqual([[REFRESH_TOKEN_KEY, 'refresh-1']]);
    expect(JSON.stringify([...storage.map.values()])).not.toContain('access-1');
    expect(store.getAccessExpiry()).toBe(Date.parse('2030-01-01T00:15:00Z'));
  });

  it('finds the refresh token again after a reload but not the access token', () => {
    const storage = memoryStorage();
    new TokenStore(storage).set(TOKENS);
    const reloaded = new TokenStore(storage);
    expect(reloaded.getAccessToken()).toBeNull();
    expect(reloaded.getRefreshToken()).toBe('refresh-1');
  });

  it('removes everything on clear', () => {
    const storage = memoryStorage();
    const store = new TokenStore(storage);
    store.set(TOKENS);
    store.clear();
    expect(store.getAccessToken()).toBeNull();
    expect(store.getRefreshToken()).toBeNull();
    expect(storage.map.size).toBe(0);
  });

  it('tells subscribers about every new token and about sign-out', () => {
    const store = new TokenStore(memoryStorage());
    const listener = vi.fn();
    const unsubscribe = store.subscribe(listener);
    store.set(TOKENS);
    store.set({ ...TOKENS, access_token: 'access-2', refresh_token: 'refresh-2' });
    store.clear();
    expect(listener.mock.calls.map((call) => call[0])).toEqual(['access-1', 'access-2', null]);
    unsubscribe();
    store.set(TOKENS);
    expect(listener).toHaveBeenCalledTimes(3);
  });

  it('falls back to memory when storage is blocked', () => {
    const blocked = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
      removeItem: () => {
        throw new Error('blocked');
      },
    };
    const store = new TokenStore(blocked);
    store.set(TOKENS);
    expect(store.getRefreshToken()).toBe('refresh-1');
    store.clear();
    expect(store.getRefreshToken()).toBeNull();
  });
});

describe('API location', () => {
  it('uses the local backend in development and the same origin in production', () => {
    expect(resolveApiBaseUrl(undefined, true)).toBe('http://127.0.0.1:8000');
    expect(resolveApiBaseUrl(undefined, false)).toBe('');
  });

  it('prefers the configured base and trims trailing slashes', () => {
    expect(resolveApiBaseUrl('https://exam.example.edu/', false)).toBe('https://exam.example.edu');
    expect(resolveApiBaseUrl(' https://exam.example.edu ', true)).toBe('https://exam.example.edu');
    expect(resolveApiBaseUrl('', true)).toBe('');
  });

  it('builds REST URLs under /api/v1', () => {
    expect(apiUrl('/exams', 'https://exam.example.edu')).toBe('https://exam.example.edu/api/v1/exams');
    expect(apiUrl('/exams', '')).toBe('/api/v1/exams');
  });

  it('builds WebSocket URLs with the matching scheme', () => {
    expect(socketUrl('/ws/monitor/e1', 'http://127.0.0.1:8000', 'http://localhost:5173')).toBe('ws://127.0.0.1:8000/api/v1/ws/monitor/e1');
    expect(socketUrl('/ws/monitor/e1', 'https://exam.example.edu', 'https://portal.example.edu')).toBe('wss://exam.example.edu/api/v1/ws/monitor/e1');
    // Same-origin deployment: derive from the page.
    expect(socketUrl('/ws/monitor/e1', '', 'https://portal.example.edu')).toBe('wss://portal.example.edu/api/v1/ws/monitor/e1');
  });
});
