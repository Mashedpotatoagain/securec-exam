import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readdir, readFile, rm, utimes, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ExamMode } from '../../electron/examMode';
import { assertTrustedSender, IpcDenied } from '../../electron/ipc';
import { applySessionLockdown, contentSecurityPolicy, isPendingServerCheck, isRequestAllowed, resolveRendererPath } from '../../electron/lockdown';
import { pkcePair, runDesktopOidc } from '../../electron/oidc';
import { combineRemote, type PreflightSeen, runClientPreflight } from '../../electron/preflight';
import { checkServer } from '../../electron/serverCheck';
import type { PlatformAdapter, ProbeResult } from '../../platform/types';
import { type Cipher, RecoveryStore } from '../../recovery/store';

const SESSION = '3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b';
const Q1 = '11111111-1111-4111-8111-111111111111';
const Q2 = '22222222-2222-4222-8222-222222222222';
const sha = (text: string) => createHash('sha256').update(text, 'utf8').digest('hex');

/** A reversible stand-in for operating-system encryption. */
const xorCipher: Cipher = {
  available: () => true,
  encrypt: (text) => Buffer.from(Buffer.from(text, 'utf8').map((b) => b ^ 0x5a)),
  decrypt: (data) => Buffer.from(data.map((b) => b ^ 0x5a)).toString('utf8'),
};
const noCipher: Cipher = { available: () => false, encrypt: () => Buffer.alloc(0), decrypt: () => '' };

function record(questionId: string, revisionNo: number, source: string, acknowledged = false) {
  return { sessionId: SESSION, questionId, revisionNo, source, sha256: sha(source), createdAt: '2026-01-01T00:00:00Z', acknowledged };
}

describe('recovery store', () => {
  let dir: string;
  let store: RecoveryStore;

  beforeEach(async () => {
    dir = await mkdtemp(path.join(os.tmpdir(), 'securec-recovery-'));
    store = new RecoveryStore(dir, xorCipher);
  });
  afterEach(async () => {
    await rm(dir, { recursive: true, force: true });
  });

  it('survives a restart: a new instance reads back the newest revision of each question', async () => {
    await store.save(record(Q1, 1, 'int a;'));
    await store.save(record(Q1, 2, 'int a = 1;'));
    await store.save(record(Q2, 1, 'int b;', true));
    const reopened = new RecoveryStore(dir, xorCipher);
    const loaded = (await reopened.load(SESSION)).sort((a, b) => a.questionId.localeCompare(b.questionId));
    expect(loaded.map((r) => [r.questionId, r.revisionNo, r.source, r.acknowledged, r.acknowledgedRevisionNo])).toEqual([
      [Q1, 2, 'int a = 1;', false, 0],
      [Q2, 1, 'int b;', true, 1],
    ]);
  });

  it('does not store the source in readable form when encryption is available', async () => {
    const secret = 'int very_recognisable_identifier = 12345;';
    await store.save(record(Q1, 1, secret));
    const files = await readdir(path.join(dir, SESSION));
    const raw = await readFile(path.join(dir, SESSION, files[0] as string));
    expect(raw.includes(Buffer.from('very_recognisable_identifier'))).toBe(false);
    expect(raw.subarray(0, 4).toString()).toBe('SCX1');
    expect(raw[4]).toBe(1);
  });

  it('still works, and says so, when encryption is unavailable', async () => {
    const plain = new RecoveryStore(dir, noCipher);
    await plain.save(record(Q1, 1, 'int a;'));
    expect((await plain.load(SESSION))[0]?.source).toBe('int a;');
    expect((await plain.health()).encrypted).toBe(false);
    expect((await store.health()).encrypted).toBe(true);
  });

  it('an older revision never overwrites a newer one', async () => {
    await store.save(record(Q1, 5, 'newer'));
    await store.save(record(Q1, 3, 'older'));
    expect((await store.load(SESSION))[0]).toMatchObject({ revisionNo: 5, source: 'newer' });
  });

  it('tracks which revision the server acknowledged', async () => {
    await store.save(record(Q1, 1, 'one'));
    await store.markAcknowledged(SESSION, Q1, 1);
    expect((await store.load(SESSION))[0]).toMatchObject({ acknowledged: true, acknowledgedRevisionNo: 1 });
    await store.save(record(Q1, 2, 'two'));
    expect((await store.load(SESSION))[0]).toMatchObject({ revisionNo: 2, acknowledged: false, acknowledgedRevisionNo: 1 });
  });

  it('skips a corrupted record instead of offering damaged work', async () => {
    await store.save(record(Q1, 1, 'good'));
    await store.save(record(Q2, 1, 'will be damaged'));
    const damaged = path.join(dir, SESSION, `${Q2}.rec`);
    const bytes = await readFile(damaged);
    bytes[bytes.length - 3] = (bytes[bytes.length - 3] ?? 0) ^ 0xff;
    await writeFile(damaged, bytes);
    await writeFile(path.join(dir, SESSION, 'garbage.rec'), 'not a record');
    expect((await store.load(SESSION)).map((r) => r.source)).toEqual(['good']);
  });

  it('refuses a record whose checksum does not match its source', async () => {
    await expect(store.save({ ...record(Q1, 1, 'text'), sha256: 'a'.repeat(64) })).rejects.toThrow(/checksum/);
  });

  it.each(['../../outside', '..\\..\\Windows', 'C:\\Windows\\System32', '/etc', '', 'not-a-uuid', `${SESSION}/../x`])(
    'rejects the identifier %j, so nothing can be written outside the store',
    async (bad) => {
      await expect(store.save({ ...record(Q1, 1, 'x'), sessionId: bad })).rejects.toThrow(/invalid/);
      await expect(store.save({ ...record(Q1, 1, 'x'), questionId: bad })).rejects.toThrow(/invalid/);
      await expect(store.load(bad)).rejects.toThrow(/invalid/);
      await expect(store.clear(bad)).rejects.toThrow(/invalid/);
    },
  );

  it('clears a session without touching another', async () => {
    const other = '99999999-9999-4999-8999-999999999999';
    await store.save(record(Q1, 1, 'mine'));
    await store.save({ ...record(Q1, 1, 'theirs'), sessionId: other });
    await store.clear(SESSION);
    expect(await store.load(SESSION)).toEqual([]);
    expect((await store.load(other))[0]?.source).toBe('theirs');
  });

  it('keeps unsent security events across a restart and removes the file when the queue empties', async () => {
    const events = [{ client_event_id: 'a1b2c3d4e5', category: 'EXTERNAL_PASTE_BLOCKED' }];
    await store.saveEvents(SESSION, events);
    expect(await new RecoveryStore(dir, xorCipher).loadEvents(SESSION)).toEqual(events);
    await store.saveEvents(SESSION, []);
    expect(await store.loadEvents(SESSION)).toEqual([]);
    expect(await store.load(SESSION)).toEqual([]);
  });

  it('reports health by actually writing and reading back', async () => {
    const health = await store.health();
    expect(health.writable).toBe(true);
    expect(health.freeBytes === null || health.freeBytes > 0).toBe(true);
    expect((await readdir(dir)).filter((n) => n.startsWith('.probe'))).toEqual([]);
    const broken = new RecoveryStore(path.join(dir, 'file-not-dir'), xorCipher);
    await writeFile(path.join(dir, 'file-not-dir'), 'x');
    expect((await broken.health()).writable).toBe(false);
  });

  it('removes copies nothing has touched for the retention period, and only those', async () => {
    const stale = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
    await store.save(record(Q1, 1, 'int recent;'));
    await store.save({ ...record(Q1, 1, 'int old;'), sessionId: stale });
    await mkdir(path.join(dir, 'not-a-session'));
    await writeFile(path.join(dir, 'not-a-session', 'keep.txt'), 'x');
    const day = 24 * 3600 * 1000;

    // Nothing is old enough yet.
    expect(await store.purgeOlderThan(30 * day)).toBe(0);
    // Seen from 40 days later, both copies are stale...
    expect(await store.purgeOlderThan(30 * day, Date.now() + 40 * day)).toBe(2);
    expect((await readdir(dir)).sort()).toEqual(['not-a-session']); // ...and nothing else was touched

    // A copy that was written recently survives while an old one goes.
    await store.save(record(Q1, 2, 'int recent = 2;'));
    await store.save({ ...record(Q1, 1, 'int old;'), sessionId: stale });
    const longAgo = new Date(Date.now() - 45 * day);
    for (const name of await readdir(path.join(dir, stale))) await utimes(path.join(dir, stale, name), longAgo, longAgo);
    await utimes(path.join(dir, stale), longAgo, longAgo);
    expect(await store.purgeOlderThan(30 * day)).toBe(1);
    expect(await store.load(stale)).toEqual([]);
    expect((await store.load(SESSION)).map((r) => r.source)).toEqual(['int recent = 2;']);
    // A missing folder is not an error.
    expect(await new RecoveryStore(path.join(dir, 'missing'), xorCipher).purgeOlderThan(day)).toBe(0);
  });
});

describe('examination mode', () => {
  const windowThat = (answers: boolean[], destroyedAfter = Infinity) => {
    let calls = 0;
    return {
      isKiosk: () => answers[Math.min(calls++, answers.length - 1)] ?? false,
      isDestroyed: () => calls >= destroyedAfter,
      get calls() {
        return calls;
      },
    };
  };

  it('reports kiosk mode only once the window confirms it', async () => {
    expect(await ExamMode.confirmKiosk(windowThat([true]), 200, 10)).toBe(true);
    // Some platforms switch a moment after being asked.
    const slow = windowThat([false, false, false, true]);
    expect(await ExamMode.confirmKiosk(slow, 500, 10)).toBe(true);
    expect(slow.calls).toBe(4);
  });

  it('does not claim kiosk mode when the window never enters it', async () => {
    expect(await ExamMode.confirmKiosk(windowThat([false]), 60, 10)).toBe(false);
    expect(await ExamMode.confirmKiosk(windowThat([false], 2), 500, 10)).toBe(false); // the window went away
  });

  it('says which platforms can exclude the window from screen capture', () => {
    expect(ExamMode.contentProtectionSupport('win32', 26200).status).toBe('SUPPORTED_ACTIVE');
    expect(ExamMode.contentProtectionSupport('win32', 18363).status).toBe('UNSUPPORTED'); // before Windows 10 2004
    expect(ExamMode.contentProtectionSupport('win32', null).status).toBe('UNSUPPORTED');
    expect(ExamMode.contentProtectionSupport('darwin', null).detail).toContain('may still record');
    expect(ExamMode.contentProtectionSupport('linux', null).status).toBe('UNSUPPORTED');
  });

  it('describes capture exclusion as a capability at the checks, not as something already in force', () => {
    // Preflight runs before the examination starts and tries no capture tool: it may say "can", not "is".
    const windows = ExamMode.contentProtectionSupport('win32', 26200);
    expect(windows.detail).toContain('can exclude');
    expect(windows.detail).toContain('does not test it');
    expect(windows.detail).not.toMatch(/is excluded/);
    expect(windows.requestable).toBe(true);
    expect(ExamMode.contentProtectionSupport('win32', 18363).requestable).toBe(false);
  });

  it('never reports capture exclusion as a pass on macOS, where the application cannot tell', () => {
    const mac = ExamMode.contentProtectionSupport('darwin', null);
    expect(mac.status).toBe('UNABLE_TO_VERIFY');
    expect(mac.requestable).toBe(true); // the window is still marked as not shareable; it is not relied on
  });
});

describe('request allow-list', () => {
  const packaged = { devServerOrigin: '', serverOrigin: () => 'https://exam.college.edu', isPackaged: true };

  it('allows only the application itself and the examination server', () => {
    for (const url of [
      'app://securec/index.html',
      'app://securec/assets/editor.worker-abc.js',
      'blob:app://securec/5f1c',
      'https://exam.college.edu/api/v1/sessions/join',
      'wss://exam.college.edu/api/v1/ws/session/1',
    ]) {
      expect(isRequestAllowed(url, packaged), url).toBe(true);
    }
  });

  it('cancels everything else', () => {
    for (const url of [
      'https://www.google.com/search?q=sum+of+digits+in+c',
      'https://chat.openai.com/',
      'https://exam.college.edu.evil.example/api',
      'http://exam.college.edu/api',
      'https://exam.college.edu:8443/api',
      'file:///C:/Users/student/Desktop/answers.c',
      'app://other-host/index.html',
      'devtools://devtools/bundled/inspector.html',
      'http://127.0.0.1:5174/src/main.tsx',
      'ftp://exam.college.edu/x',
      'chrome-extension://abc/script.js',
    ]) {
      expect(isRequestAllowed(url, packaged), url).toBe(false);
    }
  });

  it('allows nothing external before a server is configured', () => {
    const unconfigured = { ...packaged, serverOrigin: () => '' };
    expect(isRequestAllowed('https://exam.college.edu/api/v1/health', unconfigured)).toBe(false);
    expect(isRequestAllowed('app://securec/index.html', unconfigured)).toBe(true);
  });

  it('permits the dev server and developer tools only in an unpackaged build', () => {
    const dev = { devServerOrigin: 'http://127.0.0.1:5174', serverOrigin: () => 'http://127.0.0.1:8000', isPackaged: false };
    expect(isRequestAllowed('http://127.0.0.1:5174/src/main.tsx', dev)).toBe(true);
    expect(isRequestAllowed('devtools://devtools/bundled/inspector.html', dev)).toBe(true);
    expect(isRequestAllowed('https://www.google.com/', dev)).toBe(false);
  });
});

describe('verifying a server address the student typed', () => {
  const HEALTH = 'https://exam.college.edu/api/v1/health';

  /** The request filter as the application installs it, with the handler it registered. */
  function installedFilter(context: { serverOrigin: string; pendingOrigin: string }) {
    type Details = { url: string; webContentsId?: number };
    let handler: ((details: Details, callback: (response: { cancel: boolean }) => void) => void) | null = null;
    const session = {
      webRequest: {
        onBeforeRequest: (listener: typeof handler) => {
          handler = listener;
        },
      },
      setPermissionRequestHandler: () => undefined,
      setPermissionCheckHandler: () => undefined,
      setDevicePermissionHandler: () => undefined,
      setDisplayMediaRequestHandler: () => undefined,
      on: () => undefined,
    };
    applySessionLockdown(session as unknown as Parameters<typeof applySessionLockdown>[0], {
      rendererDir: '/opt/securec/dist',
      devServerOrigin: '',
      serverOrigin: () => context.serverOrigin,
      pendingServerOrigin: () => context.pendingOrigin,
      isPackaged: true,
    });
    /** Whether a request would be let through. A request from a page carries its window's identifier. */
    return (url: string, fromPage = false): boolean => {
      let cancelled = true;
      handler?.(fromPage ? { url, webContentsId: 7 } : { url }, (response) => {
        cancelled = response.cancel;
      });
      return !cancelled;
    };
  }

  it('admits the health check of the address being verified, from the main process only', () => {
    const context = { serverOrigin: '', pendingOrigin: '' };
    const passes = installedFilter(context);
    // Nothing is configured and nothing is being verified: the filter cancels the request, as it should.
    expect(passes(HEALTH)).toBe(false);

    context.pendingOrigin = 'https://exam.college.edu';
    expect(passes(HEALTH)).toBe(true);
    expect(passes(HEALTH, true)).toBe(false); // a page may not use the exception
    expect(passes('https://exam.college.edu/api/v1/auth/config')).toBe(false); // only the health check
    expect(passes(`${HEALTH}?next=https://evil.example/`)).toBe(false);
    expect(passes('https://exam.college.edu.evil.example/api/v1/health')).toBe(false);
    expect(passes('http://exam.college.edu/api/v1/health')).toBe(false);

    context.pendingOrigin = '';
    expect(passes(HEALTH)).toBe(false); // the exception ends with the check
  });

  it('states the rule on its own terms', () => {
    expect(isPendingServerCheck(HEALTH, false, 'https://exam.college.edu')).toBe(true);
    expect(isPendingServerCheck(HEALTH, true, 'https://exam.college.edu')).toBe(false);
    expect(isPendingServerCheck(HEALTH, false, '')).toBe(false);
    expect(isPendingServerCheck('/api/v1/health', false, '')).toBe(false);
  });

  /** A check wired to the real filter: `fetch` reaches the "server" only if the filter lets it through. */
  function checkHarness(respond: () => Response, options: { serverLocked?: boolean; announce?: boolean } = {}) {
    const context = { serverOrigin: '', pendingOrigin: '' };
    const passes = installedFilter(context);
    const requested: string[] = [];
    const accepted: string[] = [];
    const run = (url: string) =>
      checkServer(url, {
        serverLocked: options.serverLocked ?? false,
        allowInsecureHttp: false,
        fetch: async (target) => {
          if (!passes(target)) throw new Error('net::ERR_BLOCKED_BY_CLIENT');
          requested.push(target);
          return respond();
        },
        setPendingOrigin: (origin) => {
          if (options.announce !== false) context.pendingOrigin = origin;
        },
        accept: (origin) => {
          accepted.push(origin);
          context.serverOrigin = origin;
        },
      });
    return { run, requested, accepted, context };
  }
  const health = (service: string) => () =>
    new Response(JSON.stringify({ data: { service, institution: 'Demonstration Institute', min_client_version: '0.1.0' } }), { status: 200 });

  it('accepts a SecureC Exam server although no server was configured before', async () => {
    const { run, requested, accepted, context } = checkHarness(health('securec-exam'));
    const result = await run('https://exam.college.edu');
    expect(result).toEqual({ ok: true, origin: 'https://exam.college.edu', institution: 'Demonstration Institute', minClientVersion: '0.1.0', reason: '' });
    expect(requested).toEqual([HEALTH]);
    expect(accepted).toEqual(['https://exam.college.edu']);
    expect(context.pendingOrigin).toBe(''); // nothing stays admitted beyond the configured server
  });

  it('would be stopped by its own request filter if it did not announce the address it is verifying', async () => {
    const { run, requested, accepted } = checkHarness(health('securec-exam'), { announce: false });
    const result = await run('https://exam.college.edu');
    expect(result.ok).toBe(false);
    expect(result.reason).toContain('could not be reached');
    expect(requested).toEqual([]);
    expect(accepted).toEqual([]);
  });

  it('accepts plain http only for this computer, and refuses other addresses before asking them anything', async () => {
    const local = checkHarness(health('securec-exam'));
    expect((await local.run('http://127.0.0.1:8000')).ok).toBe(true);
    expect(local.requested).toEqual(['http://127.0.0.1:8000/api/v1/health']);

    const lan = checkHarness(health('securec-exam'));
    expect(await lan.run('http://192.168.1.20:8000')).toMatchObject({ ok: false, reason: 'The examination server must use https.' });
    expect(lan.requested).toEqual([]);
  });

  it('refuses a server that is not SecureC Exam, a failing server and an unreachable one, and ends the exception each time', async () => {
    const other = checkHarness(health('something-else'));
    expect(await other.run('https://exam.college.edu')).toMatchObject({ ok: false, reason: 'That address is not a SecureC Exam server.' });
    expect(other.accepted).toEqual([]);
    expect(other.context.pendingOrigin).toBe('');

    const failing = checkHarness(() => new Response('nope', { status: 503 }));
    expect((await failing.run('https://exam.college.edu')).reason).toContain('503');
    expect(failing.context.pendingOrigin).toBe('');

    const unreachable = checkHarness(() => {
      throw new Error('net::ERR_CONNECTION_REFUSED');
    });
    expect((await unreachable.run('https://exam.college.edu')).reason).toContain('could not be reached');
    expect(unreachable.context.pendingOrigin).toBe('');
  });

  it('never asks anything when the installer fixed the address', async () => {
    const { run, requested } = checkHarness(health('securec-exam'), { serverLocked: true });
    expect(await run('https://other.example.edu')).toMatchObject({ ok: false, reason: 'The server address is set by your institution and cannot be changed.' });
    expect(requested).toEqual([]);
  });
});

describe('bundled page serving', () => {
  const root = path.resolve('/opt/securec/dist');

  it('resolves files inside the renderer directory', () => {
    expect(resolveRendererPath(root, '/')).toBe(path.join(root, 'index.html'));
    expect(resolveRendererPath(root, '/assets/index-abc.js')).toBe(path.join(root, 'assets', 'index-abc.js'));
  });

  it.each(['/../main.cjs', '/assets/../../secrets.txt', '/%2e%2e/%2e%2e/etc/passwd', '/..%5c..%5cWindows%5cwin.ini', '/a%00.html', '/%zz'])(
    'refuses the traversal attempt %s',
    (requestPath) => {
      const resolved = resolveRendererPath(root, requestPath);
      expect(resolved === null || resolved.startsWith(root + path.sep)).toBe(true);
      if (requestPath.includes('..') && !requestPath.includes('%5c')) expect(resolved).toBeNull();
    },
  );

  it('builds a Content Security Policy that names only the examination server', () => {
    const policy = contentSecurityPolicy('https://exam.college.edu');
    expect(policy).toContain("default-src 'none'");
    expect(policy).toContain("script-src 'self'");
    expect(policy).toContain("connect-src 'self' https://exam.college.edu wss://exam.college.edu");
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy).not.toContain("'unsafe-eval'");
    expect(policy).not.toMatch(/script-src[^;]*unsafe-inline/);
    expect(contentSecurityPolicy('http://127.0.0.1:8000')).toContain('http://127.0.0.1:8000 ws://127.0.0.1:8000');
    expect(contentSecurityPolicy('')).toContain("connect-src 'self';");
  });
});

describe('IPC sender validation', () => {
  const mainFrame = { url: 'app://securec/index.html' };
  const policy = { allowedWebContentsId: () => 7, isAppUrl: (url: string) => url.startsWith('app://securec/') };
  const event = (overrides: Record<string, unknown>) =>
    ({ sender: { id: 7, mainFrame }, senderFrame: mainFrame, ...overrides }) as unknown as Parameters<typeof assertTrustedSender>[0];

  it('accepts the top-level frame of the application window', () => {
    expect(() => assertTrustedSender(event({}), policy)).not.toThrow();
  });

  it('refuses another window, a sub-frame, a foreign page and a missing frame', () => {
    const subFrame = { url: 'app://securec/index.html' };
    const cases = [
      event({ sender: { id: 8, mainFrame } }),
      event({ senderFrame: subFrame }),
      event({ sender: { id: 7, mainFrame: { url: 'https://evil.example/' } }, senderFrame: undefined }),
      event({ senderFrame: null }),
    ];
    for (const bad of cases) expect(() => assertTrustedSender(bad, policy)).toThrow(IpcDenied);
    const foreign = { url: 'https://evil.example/index.html' };
    expect(() => assertTrustedSender(event({ sender: { id: 7, mainFrame: foreign }, senderFrame: foreign }), policy)).toThrow(IpcDenied);
    expect(() => assertTrustedSender(event({}), { ...policy, allowedWebContentsId: () => null })).toThrow(IpcDenied);
  });
});

describe('client preflight', () => {
  const ok: ProbeResult = { status: 'SUPPORTED_ACTIVE', detail: 'ok' };

  function adapter(overrides: Partial<PlatformAdapter> = {}): PlatformAdapter {
    return {
      platform: 'windows',
      describe: async () => 'Windows 11',
      operatingSystem: async () => ok,
      virtualMachine: async () => ok,
      remoteSession: async () => ok,
      runningProcessNames: async () => ['chrome', 'explorer', 'code'],
      createForegroundProbe: () => ({
        supported: true, unsupportedReason: '', start: async () => undefined,
        sample: async () => ({ kind: 'self' as const, process: 'securec exam' }), stop: () => undefined,
      }),
      ...overrides,
    };
  }

  function environment(a: PlatformAdapter | null, health = { writable: true, encrypted: true, freeBytes: 5e9 as number | null }) {
    return {
      adapter: a,
      store: { health: async () => health } as unknown as RecoveryStore,
      displayCount: () => 1,
      canEnterKiosk: () => true,
      contentProtection: () => ok,
      accessibility: () => ok,
    };
  }
  const options = { prohibitedCategories: ['remote_access', 'screen_sharing', 'screen_capture'], maxDisplays: 1 };
  const byKey = (items: Awaited<ReturnType<typeof runClientPreflight>>) => Object.fromEntries(items.map((i) => [i.key, i]));

  it('reports every client check, all passing on a clean machine', async () => {
    const items = await runClientPreflight(environment(adapter()), options);
    expect(items.map((i) => i.key)).toEqual([
      'operating_system', 'kiosk_mode', 'focus_monitoring', 'foreground_detection', 'content_protection',
      'virtual_machine', 'remote_access', 'prohibited_apps', 'display_configuration', 'recovery_storage',
      'disk_space', 'accessibility',
    ]);
    expect(items.every((i) => i.status === 'SUPPORTED_ACTIVE')).toBe(true);
    expect(byKey(items).display_configuration?.data).toEqual({ display_count: 1 });
  });

  it('flags running prohibited applications and reports only their labels', async () => {
    const items = byKey(
      await runClientPreflight(environment(adapter({ runningProcessNames: async () => ['chrome', 'anydesk', 'obs64', 'whatsapp'] })), options),
    );
    expect(items.remote_access).toMatchObject({ status: 'POTENTIAL_VIOLATION', data: { matched: ['anydesk'] } });
    expect(items.prohibited_apps).toMatchObject({ status: 'POTENTIAL_VIOLATION', data: { matched: ['obs'] } });
    const serialised = JSON.stringify(items);
    expect(serialised).not.toContain('whatsapp');
    expect(serialised).not.toContain('chrome');
  });

  it('tells examination mode what it saw, so that what appears afterwards can be told apart', async () => {
    const seen: PreflightSeen[] = [];
    const noting = (a: PlatformAdapter | null) => ({ ...environment(a), displayCount: () => 2, noteSeen: (s: PreflightSeen) => seen.push(s) });
    await runClientPreflight(noting(adapter({ runningProcessNames: async () => ['chrome', 'anydesk', 'obs64', 'whatsapp'] })), options);
    await runClientPreflight(noting(adapter()), options);
    await runClientPreflight(noting(adapter({ runningProcessNames: async () => { throw new Error('denied'); } })), options);
    expect(seen).toEqual([
      { matches: ['anydesk:application', 'obs:application'], displays: 2 },
      { matches: [], displays: 2 },
      { matches: null, displays: 2 }, // the list could not be read: nothing is taken as seen
    ]);
    // Only entries of the prohibited list are noted, never the other names.
    expect(JSON.stringify(seen)).not.toContain('whatsapp');
  });

  it('a confirmed remote session outranks everything else', async () => {
    const rdp: ProbeResult = { status: 'CONFIRMED_CONDITION', detail: 'RDP', data: { indicator: 'rdp_session' } };
    const items = byKey(await runClientPreflight(environment(adapter({ remoteSession: async () => rdp })), options));
    expect(items.remote_access?.status).toBe('CONFIRMED_CONDITION');
  });

  it('reports what cannot be determined as unverifiable, never as a pass', async () => {
    const throwing = adapter({
      virtualMachine: async () => {
        throw new Error('WMI unavailable');
      },
      runningProcessNames: async () => null,
      createForegroundProbe: () => ({
        supported: false, unsupportedReason: 'Wayland does not let an application see which other application has focus.',
        start: async () => undefined, sample: async () => ({ kind: 'unknown' as const, process: '' }), stop: () => undefined,
      }),
    });
    const items = byKey(await runClientPreflight(environment(throwing, { writable: true, encrypted: false, freeBytes: null }), options));
    expect(items.virtual_machine?.status).toBe('UNABLE_TO_VERIFY');
    expect(items.remote_access?.status).toBe('UNABLE_TO_VERIFY');
    expect(items.prohibited_apps?.status).toBe('UNABLE_TO_VERIFY');
    expect(items.foreground_detection).toMatchObject({ status: 'UNSUPPORTED' });
    expect(items.foreground_detection?.detail).toContain('Wayland');
    expect(items.disk_space?.status).toBe('UNABLE_TO_VERIFY');
    expect(items.recovery_storage?.detail).toContain('unencrypted');
  });

  it('reports an unsupported operating system for every platform probe', async () => {
    const items = byKey(await runClientPreflight(environment(null), options));
    for (const key of ['operating_system', 'virtual_machine', 'remote_access', 'prohibited_apps', 'foreground_detection']) {
      expect(items[key]?.status, key).toBe('UNSUPPORTED');
    }
  });

  it('reports extra displays, low disk space and an unwritable store', async () => {
    const env = { ...environment(adapter(), { writable: false, encrypted: true, freeBytes: 50 * 1024 * 1024 }), displayCount: () => 3 };
    const items = byKey(await runClientPreflight(env, options));
    expect(items.display_configuration).toMatchObject({ status: 'POTENTIAL_VIOLATION', data: { display_count: 3 } });
    expect(items.disk_space?.status).toBe('POTENTIAL_VIOLATION');
    expect(items.recovery_storage?.status).toBe('CONFIRMED_CONDITION');
  });

  it('combines the session probe and the process check conservatively', () => {
    const unverifiable: ProbeResult = { status: 'UNABLE_TO_VERIFY', detail: 'no signal' };
    const service: ProbeResult = { status: 'UNABLE_TO_VERIFY', detail: 'service installed' };
    const running: ProbeResult = { status: 'POTENTIAL_VIOLATION', detail: 'AnyDesk' };
    expect(combineRemote(ok, ok).status).toBe('SUPPORTED_ACTIVE');
    expect(combineRemote(unverifiable, ok).status).toBe('UNABLE_TO_VERIFY');
    expect(combineRemote(ok, service).status).toBe('UNABLE_TO_VERIFY');
    expect(combineRemote(ok, running).status).toBe('POTENTIAL_VIOLATION');
    expect(combineRemote(ok, null).status).toBe('UNABLE_TO_VERIFY');
  });
});

describe('desktop institutional sign-in', () => {
  it('generates an S256 PKCE pair', () => {
    const { verifier, challenge } = pkcePair();
    expect(verifier).toMatch(/^[A-Za-z0-9_-]{43,128}$/);
    expect(challenge).toBe(createHash('sha256').update(verifier, 'ascii').digest('base64url'));
  });

  it('opens only the examination server and returns the code with its verifier', async () => {
    const opened: string[] = [];
    const result = await runDesktopOidc('https://exam.college.edu', async (target) => {
      opened.push(target);
      const url = new URL(target);
      const redirect = url.searchParams.get('redirect_uri') as string;
      // The browser comes back from the server with a hand-off code and the same state.
      const response = await fetch(`${redirect}?code=${'h'.repeat(43)}&state=${url.searchParams.get('state')}`);
      expect(response.status).toBe(200);
      expect(await response.text()).toContain('Sign-in complete');
    });
    const url = new URL(opened[0] as string);
    expect(url.origin + url.pathname).toBe('https://exam.college.edu/api/v1/auth/oidc/start');
    expect(url.searchParams.get('client')).toBe('desktop');
    expect(url.searchParams.get('redirect_uri')).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/callback$/);
    expect(result.code).toBe('h'.repeat(43));
    expect(createHash('sha256').update(result.codeVerifier, 'ascii').digest('base64url')).toBe(url.searchParams.get('code_challenge'));
  });

  it('rejects a callback with the wrong state', async () => {
    const attempt = runDesktopOidc('https://exam.college.edu', async (target) => {
      const redirect = new URL(target).searchParams.get('redirect_uri') as string;
      const response = await fetch(`${redirect}?code=${'h'.repeat(43)}&state=forged`);
      expect(response.status).toBe(400);
    });
    await expect(attempt).rejects.toThrow(/not completed/);
  });

  it('fails cleanly when the browser cannot be opened', async () => {
    const failing = vi.fn().mockRejectedValue(new Error('no browser'));
    await expect(runDesktopOidc('https://exam.college.edu', failing)).rejects.toThrow(/browser/);
  });
});
