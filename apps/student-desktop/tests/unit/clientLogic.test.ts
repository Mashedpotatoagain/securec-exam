import { createHash } from 'node:crypto';

import type { EventsResponse, RevisionAck, RevisionUpload, SecurityEventReport, TokenBundle } from '@securec/shared-types';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiClient, ApiError } from '../../src/api/client';
import { SessionSocket, socketUrl } from '../../src/api/socket';
import { ActivityTracker, BUCKET_MS } from '../../src/exam/activity';
import { type AutosaveDeps, type LocalRecord, RevisionManager } from '../../src/exam/autosave';
import { ServerClock } from '../../src/exam/clock';
import { EventQueue } from '../../src/exam/eventQueue';

const sha = async (text: string) => createHash('sha256').update(text, 'utf8').digest('hex');
const Q1 = '11111111-1111-4111-8111-111111111111';
const Q2 = '22222222-2222-4222-8222-222222222222';

// ----- autosave -------------------------------------------------------------

function harness() {
  const local: LocalRecord[] = [];
  const acknowledged: [string, number][] = [];
  const uploads: RevisionUpload[][] = [];
  const state = { online: true, failUpload: false, respond: null as null | ((items: RevisionUpload[]) => RevisionAck[]) };
  const deps: AutosaveDeps = {
    saveLocal: async (record) => {
      local.push(record);
    },
    markLocalAcknowledged: async (questionId, revisionNo) => {
      acknowledged.push([questionId, revisionNo]);
    },
    upload: async (items) => {
      if (state.failUpload) throw new ApiError(0, 'NETWORK_ERROR', 'The examination server could not be reached.');
      uploads.push(items);
      return state.respond
        ? state.respond(items)
        : items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'STORED' as const, sha256: item.sha256 }));
    },
    hash: sha,
    nowIso: () => '2026-01-01T00:00:00Z',
    isOnline: () => state.online,
  };
  return { manager: new RevisionManager(deps), local, acknowledged, uploads, state };
}

describe('autosave', () => {
  it('starts saved, writes a local revision after a change, and is saved again only after the server acknowledges', async () => {
    const { manager, local, uploads, acknowledged } = harness();
    await manager.init(Q1, { source: 'starter', lastRevisionNo: 0, synced: true });
    expect(manager.status().state).toBe('saved');

    manager.setSource(Q1, 'int main(void){}');
    expect(manager.status()).toMatchObject({ state: 'unsaved', pending: 1 });

    await manager.saveLocal();
    expect(local).toHaveLength(1);
    expect(local[0]).toMatchObject({ questionId: Q1, revisionNo: 1, source: 'int main(void){}', acknowledged: false });
    expect(manager.status().state).toBe('unsynced'); // on this computer, not yet on the server

    expect(await manager.sync()).toBe(true);
    expect(uploads[0]?.[0]).toMatchObject({ question_id: Q1, revision_no: 1, origin: 'ONLINE', sha256: await sha('int main(void){}') });
    expect(acknowledged).toEqual([[Q1, 1]]);
    expect(manager.status()).toMatchObject({ state: 'saved', pending: 0, lastSyncedAt: '2026-01-01T00:00:00Z' });
  });

  it('does not create a revision when the text returns to what was already saved', async () => {
    const { manager, local, uploads } = harness();
    await manager.init(Q1, { source: 'a', lastRevisionNo: 3, synced: true });
    manager.setSource(Q1, 'ab');
    manager.setSource(Q1, 'a');
    await manager.flush();
    expect(local).toEqual([]);
    expect(uploads).toEqual([]);
    expect(manager.status().state).toBe('saved');
  });

  it('numbers revisions upwards from the highest number already used', async () => {
    const { manager, local } = harness();
    await manager.init(Q1, { source: 'a', lastRevisionNo: 7, synced: true });
    manager.setSource(Q1, 'b');
    await manager.saveLocal();
    manager.setSource(Q1, 'c');
    await manager.saveLocal();
    expect(local.map((r) => r.revisionNo)).toEqual([8, 9]);
  });

  it('keeps work locally while the server is unreachable and delivers it afterwards, marked as offline', async () => {
    const { manager, local, uploads, state } = harness();
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    state.online = false;
    state.failUpload = true;
    manager.setSource(Q1, 'written offline');
    expect(await manager.flush()).toBe(false);
    expect(local).toHaveLength(1); // the work is safe on this computer
    expect(manager.status()).toMatchObject({ state: 'offline', pending: 1 });
    expect(manager.status().message).toContain('not yet on the server');

    state.online = true;
    state.failUpload = false;
    expect(await manager.sync()).toBe(true);
    expect(uploads[0]?.[0]).toMatchObject({ source: 'written offline', origin: 'OFFLINE_BUFFERED' });
    expect(manager.status().state).toBe('saved');
  });

  it('sends only the newest revision of each question', async () => {
    const { manager, uploads, state } = harness();
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    await manager.init(Q2, { source: '', lastRevisionNo: 0, synced: true });
    state.failUpload = true;
    for (const text of ['a', 'ab', 'abc']) {
      manager.setSource(Q1, text);
      await manager.flush();
    }
    manager.setSource(Q2, 'second question');
    await manager.saveLocal();
    state.failUpload = false;
    await manager.sync();
    expect(uploads).toHaveLength(1);
    expect(uploads[0]?.map((u) => [u.question_id, u.revision_no, u.source])).toEqual([
      [Q1, 3, 'abc'],
      [Q2, 1, 'second question'],
    ]);
  });

  it('does not lose an edit made while an upload was in flight', async () => {
    const { manager, state, uploads } = harness();
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    manager.setSource(Q1, 'first');
    await manager.saveLocal();
    state.respond = (items) => {
      // The student keeps typing while the request is on its way.
      manager.setSource(Q1, 'first and more');
      return items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'STORED' as const }));
    };
    expect(await manager.sync()).toBe(false);
    expect(manager.status().pending).toBe(1);
    state.respond = null;
    expect(await manager.flush()).toBe(true);
    expect(uploads[1]?.[0]).toMatchObject({ revision_no: 2, source: 'first and more' });
  });

  it('renumbers and resends after a revision-number conflict', async () => {
    const { manager, state, uploads } = harness();
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    manager.setSource(Q1, 'text');
    await manager.saveLocal();
    state.respond = (items) =>
      items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'REJECTED' as const, reason: 'REVISION_CONFLICT', latest_revision_no: 12 }));
    expect(await manager.sync()).toBe(false);
    state.respond = null;
    expect(await manager.sync()).toBe(true);
    expect(uploads[1]?.[0]).toMatchObject({ revision_no: 13, source: 'text' });
  });

  it('reports a suspended session honestly instead of claiming the work reached the examination', async () => {
    const { manager, state } = harness();
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    manager.setSource(Q1, 'typed while suspended');
    state.respond = (items) => items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'QUARANTINED' as const }));
    await manager.flush();
    const status = manager.status();
    expect(status.state).toBe('held');
    expect(status.message).toContain('not accepting changes');
  });

  it('offers held work again once the session is active, so recovered work is not left out of the submission', async () => {
    const { manager, uploads, local, state } = harness();
    // Q1 was finished before the crash and its last edit never reached the server; Q2 is in step.
    await manager.init(Q1, { source: 'recovered after a crash', lastRevisionNo: 4, synced: false, unsynced: { revisionNo: 6, createdAt: '2025-12-31T23:59:00Z' } });
    await manager.init(Q2, { source: 'unchanged', lastRevisionNo: 2, synced: true });
    // The session is awaiting recovery, so the server keeps the upload for review and does not use it.
    state.respond = (items) => items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'QUARANTINED' as const }));
    await manager.sync();
    expect(manager.status().state).toBe('held');
    expect(await manager.sync()).toBe(true); // nothing is offered again while the session is held
    expect(uploads).toHaveLength(1);

    // An invigilator authorises the recovery. The student never touches Q1 again.
    state.respond = null;
    expect(await manager.reofferHeld()).toBe(1);
    expect(manager.status()).toMatchObject({ state: 'unsynced', pending: 1 });
    expect(await manager.sync()).toBe(true);
    expect(uploads[1]).toHaveLength(1);
    expect(uploads[1]?.[0]).toMatchObject({ question_id: Q1, revision_no: 7, source: 'recovered after a crash', origin: 'OFFLINE_BUFFERED' });
    expect(local.at(-1)).toMatchObject({ questionId: Q1, revisionNo: 7, source: 'recovered after a crash' });
    expect(manager.status().state).toBe('saved');
    // Once is enough: nothing is held any more.
    expect(await manager.reofferHeld()).toBe(0);
    expect(uploads).toHaveLength(2);
  });

  it('does not offer again what the student has already replaced or what the server already uses', async () => {
    const { manager, uploads, state } = harness();
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    manager.setSource(Q1, 'typed while suspended');
    state.respond = (items) => items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'QUARANTINED' as const }));
    await manager.flush();
    state.respond = null;
    manager.setSource(Q1, 'typed after the session resumed'); // a newer edit is on its way already
    expect(await manager.reofferHeld()).toBe(0);
    await manager.flush();
    expect(uploads.at(-1)?.[0]).toMatchObject({ revision_no: 2, source: 'typed after the session resumed', origin: 'ONLINE' });
    // And with nothing held at all, the call does nothing.
    const fresh = harness();
    await fresh.manager.init(Q1, { source: 'a', lastRevisionNo: 1, synced: true });
    expect(await fresh.manager.reofferHeld()).toBe(0);
    expect(fresh.uploads).toEqual([]);
  });

  it('restores unsynchronised work found on this computer and uploads it as offline work', async () => {
    const { manager, uploads } = harness();
    await manager.init(Q1, { source: 'recovered after a crash', lastRevisionNo: 4, synced: false, unsynced: { revisionNo: 6, createdAt: '2025-12-31T23:59:00Z' } });
    expect(manager.status()).toMatchObject({ state: 'unsynced', pending: 1 });
    await manager.sync();
    expect(uploads[0]?.[0]).toMatchObject({ revision_no: 6, source: 'recovered after a crash', origin: 'OFFLINE_BUFFERED', client_created_at: '2025-12-31T23:59:00Z' });
    manager.setSource(Q1, 'continued');
    await manager.flush();
    expect(uploads[1]?.[0]?.revision_no).toBe(7);
  });

  it('provides the current text of every question for the final submission', async () => {
    const { manager } = harness();
    await manager.init(Q1, { source: 'one', lastRevisionNo: 2, synced: true });
    await manager.init(Q2, { source: '', lastRevisionNo: 0, synced: true });
    manager.setSource(Q1, 'one, edited at the last second');
    const sources = await manager.finalSources();
    expect(sources.map((s) => [s.question_id, s.revision_no, s.source])).toEqual([
      [Q1, 3, 'one, edited at the last second'],
      [Q2, 1, ''],
    ]);
    expect(sources[0]?.sha256).toBe(await sha('one, edited at the last second'));
    await manager.confirmSynced(Q1, 3, sources[0]?.sha256 as string);
    expect(manager.status().state).toBe('saved');
  });

  it('notifies subscribers and shares one upload between concurrent sync calls', async () => {
    const { manager, uploads } = harness();
    const seen: string[] = [];
    manager.subscribe((status) => seen.push(status.state));
    await manager.init(Q1, { source: '', lastRevisionNo: 0, synced: true });
    manager.setSource(Q1, 'x');
    await manager.saveLocal();
    await Promise.all([manager.sync(), manager.sync(), manager.sync()]);
    expect(uploads).toHaveLength(1);
    expect(seen).toContain('unsaved');
    expect(seen.at(-1)).toBe('saved');
  });
});

// ----- clock ----------------------------------------------------------------

describe('server clock', () => {
  it('counts down from server time using a monotonic timer, ignoring the wall clock', () => {
    let monotonic = 1000;
    let wall = Date.parse('2026-01-01T10:00:00Z');
    const clock = new ServerClock(() => monotonic, () => wall);
    expect(clock.remainingSeconds('2026-01-01T11:00:00Z')).toBeNull(); // unknown until synced

    clock.sync('2026-01-01T10:00:00Z', 1000, 1000);
    expect(clock.remainingSeconds('2026-01-01T11:00:00Z')).toBe(3600);

    monotonic += 60_000;
    wall += 60_000;
    expect(clock.remainingSeconds('2026-01-01T11:00:00Z')).toBe(3540);

    // The student sets the laptop clock back two hours: nothing changes.
    wall -= 2 * 3600_000;
    expect(clock.remainingSeconds('2026-01-01T11:00:00Z')).toBe(3540);
    // ...or forward by a day.
    wall += 26 * 3600_000;
    expect(clock.remainingSeconds('2026-01-01T11:00:00Z')).toBe(3540);
  });

  it('never shows negative time and reports how far the laptop clock is off', () => {
    let monotonic = 0;
    const clock = new ServerClock(() => monotonic, () => Date.parse('2026-01-01T10:05:00Z'));
    monotonic = 200;
    clock.sync('2026-01-01T10:00:00Z', 0, 200); // 200 ms round trip, answer read at once
    expect(clock.now()).toBe(Date.parse('2026-01-01T10:00:00Z') + 100);
    expect(clock.localOffsetMs()).toBe(5 * 60_000 - 100);
    monotonic = 200 + 2 * 3600_000;
    expect(clock.remainingSeconds('2026-01-01T11:00:00Z')).toBe(0);
    expect(clock.remainingSeconds(null)).toBeNull();
    clock.sync('not a date', 0, 0);
    expect(clock.synced).toBe(true);
  });
});

// ----- activity -------------------------------------------------------------

describe('activity tracker', () => {
  it('counts bounded intervals with editor interaction, not keystrokes', () => {
    let now = 0;
    const tracker = new ActivityTracker(() => now);
    for (let i = 0; i < 500; i += 1) tracker.noteEditorInteraction(); // a burst within one interval
    expect(tracker.takeActiveMs()).toBe(BUCKET_MS);
    expect(tracker.takeActiveMs()).toBe(0);

    now = 12_000;
    tracker.noteEditorInteraction();
    now = 61_000; // long pause: reading the question
    tracker.noteEditorInteraction();
    expect(tracker.takeActiveMs()).toBe(2 * BUCKET_MS);
    now = 91_000;
    expect(tracker.idleMs()).toBe(30_000);
    tracker.noteInterfaceInteraction(); // scrolling the question is activity, but not editing
    expect(tracker.idleMs()).toBe(0);
    expect(tracker.takeActiveMs()).toBe(0);
    tracker.restoreActiveMs(10_000);
    expect(tracker.takeActiveMs()).toBe(10_000);
  });
});

// ----- event queue ----------------------------------------------------------

describe('event queue', () => {
  const event = { category: 'EXTERNAL_PASTE_BLOCKED' as const, confidence: 'CONFIRMED' as const, detection_source: 'editor:paste-guard', details: { length: 10 } };

  function queueHarness() {
    const sent: SecurityEventReport[][] = [];
    const persisted: number[] = [];
    const outcomes: string[] = [];
    const settled: string[] = [];
    const state = { fail: null as null | 'network' | 'invalid', duplicates: false };
    const queue = new EventQueue({
      send: async (events) => {
        if (state.fail === 'network') throw new ApiError(0, 'NETWORK_ERROR', 'unreachable');
        if (state.fail === 'invalid') throw new ApiError(422, 'CATEGORY_NOT_REPORTABLE', 'no');
        sent.push(events);
        if (state.duplicates) {
          // What the server answers for an event it has already recorded: no category at all.
          const results = events.map(() => ({ event_id: 'e', duplicate: true, action: 'WARN_CONTINUE', message: '', category: null }));
          return { state: 'EXAM_ACTIVE', reason: '', results } as unknown as EventsResponse;
        }
        return {
          state: 'EXAM_ACTIVE',
          reason: '',
          results: events.map((e) => ({ event_id: 'e', duplicate: false, action: 'WARN_CONTINUE', message: 'blocked', category: e.category })),
        } satisfies EventsResponse;
      },
      persist: async (events) => {
        persisted.push(events.length);
      },
      onOutcome: (outcome) => outcomes.push(outcome.action),
      onSettled: (events) => settled.push(...events.map((e) => e.client_event_id)),
      nowIso: () => '2026-01-01T00:00:00Z',
      isRetryable: (error) => error instanceof ApiError && (error.isNetwork || error.status === 429 || error.status >= 500),
    });
    return { queue, sent, persisted, outcomes, settled, state };
  }

  it('persists each event, delivers it, and reports what the server applied', async () => {
    const { queue, sent, persisted, outcomes } = queueHarness();
    const id = queue.enqueue(event);
    expect(id).toMatch(/^[a-z0-9]{24}$/);
    expect(persisted).toEqual([1]);
    expect(await queue.flush()).toBe(true);
    expect(sent[0]?.[0]).toMatchObject({ client_event_id: id, occurred_at: '2026-01-01T00:00:00Z', category: 'EXTERNAL_PASTE_BLOCKED' });
    expect(outcomes).toEqual(['WARN_CONTINUE']);
    expect(queue.size).toBe(0);
    expect(persisted.at(-1)).toBe(0);
  });

  it('keeps events while the network is down and resends them with the same identifiers', async () => {
    const { queue, sent, state } = queueHarness();
    state.fail = 'network';
    const id = queue.enqueue(event);
    expect(await queue.flush()).toBe(false);
    expect(queue.size).toBe(1);
    state.fail = null;
    expect(await queue.flush()).toBe(true);
    expect(sent[0]?.[0]?.client_event_id).toBe(id);
  });

  it('drops events the server refuses as invalid instead of retrying forever', async () => {
    const { queue, state } = queueHarness();
    state.fail = 'invalid';
    queue.enqueue(event);
    expect(await queue.flush()).toBe(true);
    expect(queue.size).toBe(0);
  });

  it('restores events saved before a crash, ignoring duplicates and junk', async () => {
    const { queue, sent } = queueHarness();
    const saved = { ...event, client_event_id: 'restoredevent000000000001', occurred_at: '2025-12-31T23:00:00Z' };
    queue.restore([saved, saved, null, { nonsense: true }]);
    expect(queue.size).toBe(1);
    await queue.flush();
    expect(sent[0]?.[0]?.occurred_at).toBe('2025-12-31T23:00:00Z');
  });

  it('sends in batches the API accepts', async () => {
    const { queue, sent } = queueHarness();
    for (let i = 0; i < 60; i += 1) queue.enqueue(event);
    await queue.flush();
    expect(sent.map((batch) => batch.length)).toEqual([25, 25, 10]);
  });

  it('says when an event has left the queue, but not while it is still waiting to be sent', async () => {
    const { queue, settled, state } = queueHarness();
    state.fail = 'network';
    const id = queue.enqueue(event);
    await queue.flush();
    expect(settled).toEqual([]); // still queued: whatever waits on it keeps waiting
    state.fail = null;
    await queue.flush();
    expect(settled).toEqual([id]);
  });

  it('settles an event the server answers only as a duplicate, which carries no category', async () => {
    // The first answer was lost on the way back, so the report is sent again and the server
    // recognises it. Nothing may be left waiting for an outcome that names the category.
    const { queue, settled, state } = queueHarness();
    state.duplicates = true;
    const id = queue.enqueue({ ...event, category: 'EXAM_FOCUS_LOST' });
    expect(await queue.flush()).toBe(true);
    expect(settled).toEqual([id]);
  });

  it('settles events the server refuses and events pushed out of a full queue', async () => {
    const refused = queueHarness();
    refused.state.fail = 'invalid';
    const id = refused.queue.enqueue(event);
    await refused.queue.flush();
    expect(refused.settled).toEqual([id]);

    const full = queueHarness();
    full.state.fail = 'network';
    const first = full.queue.enqueue(event);
    for (let i = 0; i < 500; i += 1) full.queue.enqueue(event);
    expect(full.queue.size).toBe(500);
    expect(full.settled).toEqual([first]); // the oldest was dropped to make room, and that is reported
  });
});

// ----- API client -----------------------------------------------------------

const TOKENS: TokenBundle = {
  access_token: 'access-1', token_type: 'Bearer', expires_in: 900, access_expires_at: '', refresh_token: 'refresh-1',
  user: { id: 'u', email: 'cs001@college.edu', full_name: 'Student One', roles: ['student'], is_active: true, auth_provider: 'roster', must_change_password: false, last_login_at: null, profile: null },
};

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
}

describe('API client', () => {
  let calls: { url: string; init: RequestInit }[];
  beforeEach(() => {
    calls = [];
  });
  const client = (handler: (url: string, init: RequestInit) => Response | Promise<Response>) =>
    new ApiClient('https://exam.college.edu', async (url, init = {}) => {
      calls.push({ url, init });
      return handler(url, init);
    });

  it('unwraps the envelope and sends the bearer token', async () => {
    const api = client(() => json(200, { data: { hello: 'world' }, meta: { total: 1 } }));
    api.setTokens(TOKENS);
    const result = await api.get<{ hello: string }>('/auth/me');
    expect(result).toEqual({ data: { hello: 'world' }, meta: { total: 1 } });
    expect(calls[0]?.url).toBe('https://exam.college.edu/api/v1/auth/me');
    expect((calls[0]?.init.headers as Record<string, string>).Authorization).toBe('Bearer access-1');
    expect(calls[0]?.init.credentials).toBe('omit');
    expect(calls[0]?.init.redirect).toBe('error');
  });

  it('turns error envelopes into ApiError with code, message, details and retry hint', async () => {
    const api = client(() => json(429, { error: { code: 'RATE_LIMITED', message: 'Slow down', details: null, request_id: 'r' } }, { 'Retry-After': '7' }));
    await expect(api.get('/x')).rejects.toMatchObject({ status: 429, code: 'RATE_LIMITED', message: 'Slow down', retryAfterSeconds: 7 });
  });

  it('reports an unreachable server as a network error, distinct from a refusal', async () => {
    const api = new ApiClient('https://exam.college.edu', async () => {
      throw new TypeError('Failed to fetch');
    });
    const error = await api.get('/health', { auth: false }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).isNetwork).toBe(true);
    expect((error as ApiError).code).toBe('NETWORK_ERROR');
  });

  it('refreshes once when the token expires and repeats the request, even for concurrent requests', async () => {
    let refreshes = 0;
    const api = client((url, init) => {
      if (url.endsWith('/auth/refresh')) {
        refreshes += 1;
        const sent = JSON.parse(String(init.body)) as { refresh_token: string; retry_key: string };
        expect(sent.refresh_token).toBe('refresh-1');
        expect(sent.retry_key).toMatch(/^[0-9a-f]{48}$/);
        return json(200, { data: { ...TOKENS, access_token: 'access-2', refresh_token: 'refresh-2' } });
      }
      const auth = (init.headers as Record<string, string>).Authorization;
      return auth === 'Bearer access-2'
        ? json(200, { data: 'ok' })
        : json(401, { error: { code: 'TOKEN_EXPIRED', message: 'expired', details: null, request_id: null } });
    });
    api.setTokens(TOKENS);
    const seen: (string | null)[] = [];
    api.onTokenChange((token) => seen.push(token));
    const results = await Promise.all([api.get('/a'), api.get('/b'), api.get('/c')]);
    expect(results.map((r) => r.data)).toEqual(['ok', 'ok', 'ok']);
    expect(refreshes).toBe(1); // the refresh token is single-use; a second exchange would revoke the session
    expect(api.accessToken).toBe('access-2');
    expect(seen).toEqual(['access-2']);
  });

  it('signs out when the refresh token is no longer valid, but not on a network failure', async () => {
    const signedOut = vi.fn();
    const api = client((url) =>
      url.endsWith('/auth/refresh')
        ? json(401, { error: { code: 'REFRESH_REUSED', message: 'ended', details: null, request_id: null } })
        : json(401, { error: { code: 'TOKEN_EXPIRED', message: 'expired', details: null, request_id: null } }),
    );
    api.setTokens(TOKENS);
    api.onSignedOut = signedOut;
    await expect(api.get('/a')).rejects.toMatchObject({ code: 'REFRESH_REUSED' });
    expect(signedOut).toHaveBeenCalledOnce();
    expect(api.accessToken).toBeNull();

    const offline = new ApiClient('https://exam.college.edu', async (url) => {
      if (url.endsWith('/auth/refresh')) throw new TypeError('offline');
      return json(401, { error: { code: 'TOKEN_EXPIRED', message: 'expired', details: null, request_id: null } });
    });
    offline.setTokens(TOKENS);
    offline.onSignedOut = signedOut;
    await expect(offline.get('/a')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
    expect(offline.accessToken).toBe('access-1'); // still signed in; the examination continues when the network returns
    expect(signedOut).toHaveBeenCalledOnce();
  });

  it('repeats a renewal whose answer was lost with the same key, and uses a new key for the next renewal', async () => {
    // The server replaces the refresh token on the first attempt, but the answer never arrives.
    // The client still holds the old token; the key is what lets the server tell this repeat from a copied token.
    const renewals: { refresh_token: string; retry_key: string }[] = [];
    let expired = 'access-1';
    const api = client((url, init) => {
      if (url.endsWith('/auth/refresh')) {
        renewals.push(JSON.parse(String(init.body)) as { refresh_token: string; retry_key: string });
        if (renewals.length === 1) throw new TypeError('connection lost before the answer arrived');
        const n = renewals.length;
        return json(200, { data: { ...TOKENS, access_token: `access-${n}`, refresh_token: `refresh-${n}` } });
      }
      const auth = (init.headers as Record<string, string>).Authorization;
      return auth === `Bearer ${expired}`
        ? json(401, { error: { code: 'TOKEN_EXPIRED', message: 'expired', details: null, request_id: null } })
        : json(200, { data: 'ok' });
    });
    api.setTokens(TOKENS);
    await expect(api.get('/a')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
    expect((await api.get('/a')).data).toBe('ok'); // the next request renews again, and this time it is answered
    expect(renewals).toHaveLength(2);
    expect(renewals[1]).toEqual(renewals[0]); // the same token and the same key
    expect(api.refreshToken).toBe('refresh-2');

    // A quarter of an hour later: another renewal, another key.
    expired = 'access-2';
    expect((await api.get('/a')).data).toBe('ok');
    expect(renewals).toHaveLength(3);
    expect(renewals[2]?.refresh_token).toBe('refresh-2');
    expect(renewals[2]?.retry_key).not.toBe(renewals[0]?.retry_key);
  });
});

// ----- socket ---------------------------------------------------------------

describe('session socket', () => {
  class FakeSocket {
    static instances: FakeSocket[] = [];
    readyState = 0;
    sent: string[] = [];
    onopen: ((event: Event) => void) | null = null;
    onmessage: ((event: MessageEvent) => void) | null = null;
    onclose: ((event: CloseEvent) => void) | null = null;
    onerror: ((event: Event) => void) | null = null;
    constructor(public url: string) {
      FakeSocket.instances.push(this);
    }
    send(data: string) {
      this.sent.push(data);
    }
    close() {
      this.readyState = 3;
    }
    open() {
      this.readyState = 1;
      this.onopen?.(new Event('open'));
    }
    receive(message: unknown) {
      this.onmessage?.({ data: JSON.stringify(message) } as MessageEvent);
    }
    drop() {
      this.readyState = 3;
      this.onclose?.({} as CloseEvent);
    }
  }

  it('authenticates in the first message, never in the URL, and reconnects with backoff', () => {
    FakeSocket.instances = [];
    const timers: { fn: () => void; ms: number }[] = [];
    const messages: string[] = [];
    const statuses: boolean[] = [];
    let token = 'access-1';
    const socket = new SessionSocket({
      url: socketUrl('https://exam.college.edu', 'session-id'),
      token: () => token,
      onMessage: (message) => messages.push(message.type),
      onStatus: (connected) => statuses.push(connected),
      create: (url) => new FakeSocket(url),
      setTimer: (fn, ms) => timers.push({ fn, ms }),
      clearTimer: () => undefined,
    });
    socket.start();
    const first = FakeSocket.instances[0] as FakeSocket;
    expect(first.url).toBe('wss://exam.college.edu/api/v1/ws/session/session-id');
    expect(first.url).not.toContain('access-1');
    first.open();
    expect(JSON.parse(first.sent[0] as string)).toEqual({ type: 'auth', token: 'access-1' });
    first.receive({ type: 'ready', state: 'EXAM_ACTIVE' });
    first.receive({ type: 'announcement', id: '1', kind: 'ANNOUNCEMENT', body: 'hi', created_at: '' });
    expect(messages).toEqual(['ready', 'announcement']);
    expect(statuses).toEqual([true]);

    token = 'access-2';
    socket.reauthenticate();
    expect(JSON.parse(first.sent[1] as string)).toEqual({ type: 'auth', token: 'access-2' });

    first.drop();
    expect(statuses).toEqual([true, false]);
    expect(timers).toHaveLength(1);
    expect(timers[0]?.ms).toBeGreaterThanOrEqual(500);
    expect(timers[0]?.ms).toBeLessThanOrEqual(1000);
    timers[0]?.fn();
    expect(FakeSocket.instances).toHaveLength(2);
    (FakeSocket.instances[1] as FakeSocket).drop();
    expect(timers[1]?.ms).toBeGreaterThanOrEqual(1000); // the delay grows

    socket.stop();
    (FakeSocket.instances[1] as FakeSocket).drop();
    expect(timers).toHaveLength(2); // no reconnect after stop
  });

  it('builds ws URLs for plain-http development servers', () => {
    expect(socketUrl('http://127.0.0.1:8000', 'abc')).toBe('ws://127.0.0.1:8000/api/v1/ws/session/abc');
  });
});
