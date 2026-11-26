import { describe, expect, it } from 'vitest';

import {
  backoffDelay,
  checkServerUrl,
  compareVersions,
  formatCountdown,
  IpcValidationError,
  isSameOrigin,
  parseIpc,
  randomId,
  sha256Hex,
  utf8Length,
} from './index';

const SESSION = '3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b';

describe('checkServerUrl', () => {
  it('accepts https and normalises to the origin', () => {
    expect(checkServerUrl(' https://exam.college.edu/portal?x=1 ')).toEqual({
      ok: true,
      origin: 'https://exam.college.edu',
      reason: '',
    });
  });

  it('accepts http only for loopback unless explicitly allowed', () => {
    expect(checkServerUrl('http://127.0.0.1:8000').ok).toBe(true);
    expect(checkServerUrl('http://localhost:8000').ok).toBe(true);
    expect(checkServerUrl('http://192.168.1.10:8000').ok).toBe(false);
    expect(checkServerUrl('http://192.168.1.10:8000', true).origin).toBe('http://192.168.1.10:8000');
    expect(checkServerUrl('http://127.0.0.1.evil.example').ok).toBe(false);
  });

  it('rejects other schemes, credentials and garbage', () => {
    for (const bad of ['file:///etc/passwd', 'javascript:alert(1)', 'ftp://x', 'not a url', '', 'https://user:pw@exam.edu']) {
      expect(checkServerUrl(bad).ok, bad).toBe(false);
    }
  });
});

describe('isSameOrigin', () => {
  const origin = 'https://exam.college.edu';

  it('matches the origin for http and websocket schemes', () => {
    expect(isSameOrigin('https://exam.college.edu/api/v1/health', origin)).toBe(true);
    expect(isSameOrigin('wss://exam.college.edu/api/v1/ws/session/1', origin)).toBe(true);
    expect(isSameOrigin('ws://127.0.0.1:8000/x', 'http://127.0.0.1:8000')).toBe(true);
  });

  it('rejects look-alike hosts, other ports, downgrades and other schemes', () => {
    for (const target of [
      'https://exam.college.edu.evil.example/api',
      'https://evil.example/https://exam.college.edu',
      'https://exam.college.edu:8443/api',
      'http://exam.college.edu/api',
      'ws://exam.college.edu/api',
      'file:///C:/Windows/system32',
      'data:text/html,hi',
      'about:blank',
      'garbage',
    ]) {
      expect(isSameOrigin(target, origin), target).toBe(false);
    }
  });
});

describe('compareVersions', () => {
  it('orders numerically, not lexically', () => {
    expect(compareVersions('0.10.0', '0.9.9')).toBeGreaterThan(0);
    expect(compareVersions('1.0', '1.0.0')).toBe(0);
    expect(compareVersions('0.1.0', '2.0.0')).toBeLessThan(0);
    expect(compareVersions('1.2.3-beta.1', '1.2.3')).toBe(0);
    expect(compareVersions('junk', '0.0.1')).toBeLessThan(0);
  });
});

describe('formatCountdown', () => {
  it('formats hours, minutes and seconds and never goes negative', () => {
    expect(formatCountdown(3725)).toBe('1:02:05');
    expect(formatCountdown(599)).toBe('09:59');
    expect(formatCountdown(0)).toBe('00:00');
    expect(formatCountdown(-30)).toBe('00:00');
    expect(formatCountdown(59.9)).toBe('00:59');
  });
});

describe('backoffDelay', () => {
  it('grows exponentially, stays within bounds and is capped', () => {
    const low = () => 0;
    const high = () => 1;
    expect(backoffDelay(0, 1000, 30000, low)).toBe(500);
    expect(backoffDelay(0, 1000, 30000, high)).toBe(1000);
    expect(backoffDelay(3, 1000, 30000, high)).toBe(8000);
    expect(backoffDelay(10, 1000, 30000, high)).toBe(30000);
    expect(backoffDelay(1000, 1000, 30000, high)).toBe(30000);
    expect(backoffDelay(10, 1000, 30000, low)).toBe(15000);
  });
});

describe('identifiers and hashing', () => {
  it('generates identifiers the API accepts', () => {
    const ids = new Set(Array.from({ length: 200 }, () => randomId()));
    expect(ids.size).toBe(200);
    for (const id of ids) expect(id).toMatch(/^[a-z0-9]{24}$/);
  });

  it('computes SHA-256 as the server does', async () => {
    expect(await sha256Hex('')).toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
    expect(await sha256Hex('abc')).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
  });

  it('measures UTF-8 length, not UTF-16 length', () => {
    expect(utf8Length('abc')).toBe(3);
    expect(utf8Length('é')).toBe(2);
    expect(utf8Length('𝒞')).toBe(4);
  });
});

describe('parseIpc', () => {
  it('accepts well-formed payloads', () => {
    expect(parseIpc('recoveryLoad', { sessionId: SESSION })).toEqual({ sessionId: SESSION });
    expect(parseIpc('setFontZoom', { factor: 1.25 }).factor).toBe(1.25);
  });

  it('rejects wrong types, out-of-range values and unknown keys', () => {
    const cases: [Parameters<typeof parseIpc>[0], unknown][] = [
      ['recoveryLoad', { sessionId: '../../etc/passwd' }],
      ['recoveryLoad', { sessionId: SESSION, path: 'C:\\Windows' }],
      ['recoveryLoad', null],
      ['recoveryLoad', 'string'],
      ['setFontZoom', { factor: 50 }],
      ['setServerUrl', { url: 'x' }],
      ['recoverySave', { sessionId: SESSION, questionId: SESSION, revisionNo: 0, source: '', sha256: 'zz', createdAt: '', acknowledged: false }],
      ['enterExamMode', { sessionId: SESSION, contentProtection: 'yes', focusConfirmMs: 1500, recordForegroundProcess: true, prohibitedCategories: [], maxDisplays: 1 }],
    ];
    for (const [channel, payload] of cases) {
      expect(() => parseIpc(channel, payload), `${channel} ${JSON.stringify(payload)}`).toThrow(IpcValidationError);
    }
  });

  it('bounds the size of saved source', () => {
    const payload = {
      sessionId: SESSION,
      questionId: SESSION,
      revisionNo: 1,
      source: 'x'.repeat(300_001),
      sha256: 'a'.repeat(64),
      createdAt: '2026-01-01T00:00:00Z',
      acknowledged: false,
    };
    expect(() => parseIpc('recoverySave', payload)).toThrow(IpcValidationError);
    expect(parseIpc('recoverySave', { ...payload, source: 'int main(void){}' }).revisionNo).toBe(1);
  });
});
