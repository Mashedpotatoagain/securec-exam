/**
 * The examination runtime against a stand-in server and a stand-in main process.
 *
 * What is checked here is how the runtime reacts to the order in which answers arrive. The
 * window itself is not involved: `enterExamMode` and `leaveExamMode` are only counted.
 */

import type { ClockView, EventsResponse, PaperQuestion, Receipt, SecurityEventReport, SessionState, SessionView } from '@securec/shared-types';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { AppInfo, ExamModeResult, SecureCBridge, SecuritySignal } from '../../electron/channels';
import { ApiError } from '../../src/api/client';
import type { ExamApi } from '../../src/exam/examApi';
import { ExamRuntime } from '../../src/exam/runtime';

const SESSION_ID = '3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b';
const Q1 = '11111111-1111-4111-8111-111111111111';

const INFO: AppInfo = {
  version: '0.1.0',
  platform: 'windows',
  osVersion: 'Windows 11 (build 26200)',
  isPackaged: true,
  instanceId: 'instance0000000000000001',
  launchId: 'launch00000000000000001',
  serverOrigin: 'http://127.0.0.1:8000',
  serverLocked: false,
  recoveredFromCrash: false,
};

const QUESTION = {
  id: Q1,
  label: 'Q1',
  position: 1,
  title: 'Grade from marks',
  body: '',
  input_format: '',
  output_format: '',
  constraints: '',
  marks: 10,
  starter_code: 'int main(void) { return 0; }\n',
  limits: { cpu_time_ms: 2000, memory_kb: 131072, max_source_bytes: 102400 },
  samples: [],
  status: 'NOT_STARTED',
} as unknown as PaperQuestion;

function clock(state: SessionState): ClockView {
  return {
    server_time: new Date().toISOString(),
    state,
    exam_status: 'ACTIVE',
    deadline_at: new Date(Date.now() + 3600_000).toISOString(),
    remaining_seconds: 3600,
    reason: '',
  };
}

function session(state: SessionState = 'EXAM_ACTIVE'): SessionView {
  return {
    ...clock(state),
    session_id: SESSION_ID,
    session_code: 'ABCD1234',
    institution: 'Demonstration Institute',
    examination: { id: 'exam', name: 'Practice Examination', status: 'ACTIVE', duration_minutes: 90, compiler_standard: 'c17', is_mock: true, scheduled_start: null },
    student: { name: 'Demo Student 01', email: 'cs001@college.edu', roll_number: 'CS001', group: 'A', section: '1', department: 'Computer Science' },
    policy: {
      preset: 'STANDARD',
      autosave_local_ms: 2000,
      autosave_sync_ms: 5000,
      heartbeat_interval_s: 5,
      connectivity_mode: 'STRICT',
      offline_grace_seconds: 120,
      allow_internal_clipboard: true,
      allow_code_completion: false,
      allow_question_submit: false,
      record_foreground_process: true,
      content_protection: true,
      max_displays: 1,
      focus_confirm_ms: 1500,
      large_insert_threshold: 400,
      prohibited_categories: ['remote_access', 'screen_sharing', 'screen_capture'],
      limits: {},
      accessibility: {},
    },
    policy_acknowledged: true,
    preflight_passed: true,
    question_status: {},
  } as unknown as SessionView;
}

const RECEIPT = {
  submission_id: 'submission-1',
  receipt_code: 'ABCD-EFGH-JKLM',
  examination: { id: 'exam', name: 'Practice Examination' },
  session_code: 'ABCD1234',
  student: { name: 'Demo Student 01', roll_number: 'CS001', email: 'cs001@college.edu', group: 'A', section: '1' },
  submitted_at: '2026-01-01T10:00:00Z',
  submission_type: 'MANUAL',
  status: 'SUBMITTED',
  finalization_reason: null,
  supersedes_id: null,
  questions: [],
} as unknown as Receipt;

const ENTERED: ExamModeResult = {
  ok: true,
  kiosk: true,
  simulated: false,
  contentProtection: 'SUPPORTED_ACTIVE',
  foregroundDetection: 'SUPPORTED_ACTIVE',
  detail: '',
};

/** Stand-in for the preload bridge. Installed as `window.securec`, where the runtime looks for it. */
function installBridge() {
  let listener: ((signal: SecuritySignal) => void) | null = null;
  const bridge = {
    enterExamMode: vi.fn(async (): Promise<ExamModeResult> => ENTERED),
    leaveExamMode: vi.fn(async () => undefined),
    recoverySave: vi.fn(async () => undefined),
    recoveryLoad: vi.fn(async () => []),
    recoveryMarkAcknowledged: vi.fn(async () => undefined),
    recoveryClear: vi.fn(async () => undefined),
    eventQueueSave: vi.fn(async () => undefined),
    eventQueueLoad: vi.fn(async () => []),
    onSecuritySignal: (next: (signal: SecuritySignal) => void) => {
      listener = next;
      return () => {
        listener = null;
      };
    },
  };
  (globalThis as { window?: unknown }).window = { securec: bridge as unknown as SecureCBridge };
  return { bridge, signal: (signal: SecuritySignal) => listener?.(signal) };
}

/** Stand-in for the server. Heartbeats can be held back so that a test decides when they are answered. */
function fakeServer() {
  const heldHeartbeats: ((view: ClockView) => void)[] = [];
  const eventBatches: SecurityEventReport[][] = [];
  const state = {
    holdHeartbeats: false,
    answerEvents: null as null | ((events: SecurityEventReport[], attempt: number) => EventsResponse),
  };
  const api = {
    client: { origin: 'http://127.0.0.1:8000', accessToken: null, onTokenChange: () => () => undefined },
    paper: async () => [QUESTION],
    latestRevisions: async () => [],
    announcements: async () => [],
    heartbeat: () =>
      state.holdHeartbeats
        ? new Promise<ClockView>((resolve) => {
            heldHeartbeats.push(resolve);
          })
        : Promise.resolve(clock('EXAM_ACTIVE')),
    sendEvents: async (_sessionId: string, events: SecurityEventReport[]) => {
      eventBatches.push(events);
      if (!state.answerEvents) return { state: 'EXAM_ACTIVE', reason: '', results: [] } as EventsResponse;
      return state.answerEvents(events, eventBatches.length);
    },
    saveRevisions: async (_sessionId: string, items: { question_id: string; revision_no: number; sha256: string }[]) =>
      items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status: 'STORED', sha256: item.sha256 })),
    submit: async () => ({ receipt: RECEIPT, newlyFinalized: true }),
    receipt: async () => RECEIPT,
    emergencyExit: async () => undefined,
  };
  return { api: api as unknown as ExamApi, heldHeartbeats, eventBatches, state };
}

/** Let everything that is ready to run, run. Works with real and with fake timers. */
async function settle(): Promise<void> {
  for (let i = 0; i < 50; i += 1) await Promise.resolve();
}

const FOCUS_VERDICT: SecuritySignal = {
  type: 'focus-verdict',
  lossId: 1,
  category: 'EXAM_FOCUS_LOST',
  confidence: 'MEDIUM',
  classification: 'other_application_brief',
  process: 'notepad',
  userInitiated: false,
  durationMs: 900,
  probeStatus: 'SUPPORTED_ACTIVE',
};

/** The student switches away briefly and comes back. */
function loseAndRegainFocus(signal: (signal: SecuritySignal) => void): void {
  signal({ type: 'focus-lost', lossId: 1 });
  signal(FOCUS_VERDICT);
  signal({ type: 'focus-restored', lossId: 1, durationMs: 900 });
}

describe('examination runtime', () => {
  let runtime: ExamRuntime | null = null;

  afterEach(() => {
    runtime?.dispose();
    runtime = null;
    vi.useRealTimers();
    delete (globalThis as { window?: unknown }).window;
  });

  it('enters examination mode once at the start and releases it on the final submission', async () => {
    const { bridge } = installBridge();
    const { api } = fakeServer();
    runtime = await ExamRuntime.start(api, INFO, session());
    expect(bridge.enterExamMode).toHaveBeenCalledTimes(1);
    expect(runtime.store.get().examMode?.kiosk).toBe(true);

    await runtime.submitFinal();

    expect(bridge.leaveExamMode).toHaveBeenCalled();
    expect(runtime.store.get().finished?.receipt?.receipt_code).toBe('ABCD-EFGH-JKLM');
    expect(runtime.store.get().examMode).toBeNull();
  });

  it('reports to the server what the main process finds while examination mode is being entered', async () => {
    // A remote-access tool started in the waiting room is found by the first scan, which runs
    // inside the entry. The page used to start listening only after the entry had finished.
    const { bridge, signal } = installBridge();
    const { api, eventBatches } = fakeServer();
    bridge.enterExamMode.mockImplementationOnce(async () => {
      signal({ type: 'runtime-finding', check: 'remote_access', status: 'POTENTIAL_VIOLATION', detail: 'AnyDesk is running. Already running when examination mode was entered.', matched: ['anydesk'] });
      signal({ type: 'display-changed', displayCount: 2 });
      return ENTERED;
    });
    runtime = await ExamRuntime.start(api, INFO, session());
    await settle();
    const reported = eventBatches.flat().map((event) => event.category);
    expect(reported).toContain('REMOTE_ACCESS_INDICATOR');
    expect(reported).toContain('DISPLAY_CONFIGURATION_CHANGED');
    const finding = eventBatches.flat().find((event) => event.category === 'REMOTE_ACCESS_INDICATOR');
    expect(finding?.details).toMatchObject({ matched: ['anydesk'] });
  });

  it('does not bring examination mode back when an earlier heartbeat is answered after the final submission', async () => {
    const { bridge } = installBridge();
    const { api, heldHeartbeats, state } = fakeServer();
    state.holdHeartbeats = true;
    runtime = await ExamRuntime.start(api, INFO, session());
    await settle();
    expect(heldHeartbeats).toHaveLength(1); // sent while the examination was running, not answered yet

    await runtime.submitFinal();
    expect(runtime.store.get().finished).not.toBeNull();
    expect(bridge.enterExamMode).toHaveBeenCalledTimes(1);

    // The answer arrives only now, and it still describes the session as active.
    heldHeartbeats[0]?.(clock('EXAM_ACTIVE'));
    await settle();

    expect(bridge.enterExamMode).toHaveBeenCalledTimes(1); // the window is not taken over again
    expect(runtime.store.get().examMode).toBeNull();
    expect(runtime.store.get().session.state).toBe('SUBMITTED');
    expect(heldHeartbeats).toHaveLength(1); // and the heartbeat loop stays stopped
  });

  it('offers work recovered after a crash again once the recovery is authorised', async () => {
    vi.useFakeTimers();
    const { bridge } = installBridge();
    // The application was killed with an edit that had not reached the server.
    bridge.recoveryLoad.mockResolvedValue([
      { questionId: Q1, revisionNo: 3, source: 'typed before the crash', sha256: 'not-on-the-server', createdAt: '2026-01-01T09:59:00Z', acknowledged: false },
    ] as never);
    const { api, heldHeartbeats, state } = fakeServer();
    const uploads: { question_id: string; revision_no: number; source: string; sha256: string; origin?: string }[][] = [];
    let sessionAccepts = false;
    (api as unknown as { saveRevisions: unknown }).saveRevisions = async (_sessionId: string, items: (typeof uploads)[number]) => {
      uploads.push(items);
      // While the session awaits recovery the server keeps what it is sent for review and does not use it.
      const status = sessionAccepts ? 'STORED' : 'QUARANTINED';
      return items.map((item) => ({ question_id: item.question_id, revision_no: item.revision_no, status, sha256: item.sha256 }));
    };
    state.holdHeartbeats = true;

    runtime = await ExamRuntime.start(api, INFO, session('RECOVERY_PENDING'));
    expect(bridge.enterExamMode).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(6000);
    expect(uploads).toHaveLength(1);
    expect(uploads[0]?.[0]).toMatchObject({ revision_no: 3, source: 'typed before the crash' });
    expect(runtime.store.get().save.state).toBe('held');
    await vi.advanceTimersByTimeAsync(12000);
    expect(uploads).toHaveLength(1); // nothing more is sent while the session is held

    // An invigilator authorises the recovery; the student does not touch the question again.
    sessionAccepts = true;
    expect(heldHeartbeats.length).toBeGreaterThan(0);
    for (const answer of heldHeartbeats.splice(0)) answer(clock('EXAM_ACTIVE'));
    await vi.advanceTimersByTimeAsync(200);

    expect(bridge.enterExamMode).toHaveBeenCalledTimes(1);
    expect(uploads).toHaveLength(2);
    expect(uploads[1]?.[0]).toMatchObject({ question_id: Q1, revision_no: 4, source: 'typed before the crash', origin: 'OFFLINE_BUFFERED' });
    expect(runtime.store.get().save).toMatchObject({ state: 'saved', pending: 0 });
  });

  it('treats an entry that did not take effect as not active, and tries again', async () => {
    const { bridge } = installBridge();
    bridge.enterExamMode.mockResolvedValueOnce({ ...ENTERED, ok: false, kiosk: false, detail: 'Examination mode was released before it had been fully applied.' });
    const { api } = fakeServer();
    runtime = await ExamRuntime.start(api, INFO, session());
    await settle();
    expect(bridge.enterExamMode).toHaveBeenCalledTimes(2);
    expect(runtime.store.get().examMode?.ok).toBe(true);
  });

  it('releases the editor after a focus loss when the server answers the resent report only as a duplicate', async () => {
    vi.useFakeTimers();
    const { signal } = installBridge();
    const { api, eventBatches, state } = fakeServer();
    state.answerEvents = (events, attempt) => {
      // First attempt: the server records the events, but its answer is lost on the way back.
      if (attempt === 1) throw new ApiError(0, 'NETWORK_ERROR', 'The examination server could not be reached.');
      // Sent again: the server recognises them. Its answer for a duplicate names no category.
      const results = events.map(() => ({ event_id: 'e', duplicate: true, action: 'WARN_CONTINUE', message: '', category: null }));
      return { state: 'EXAM_ACTIVE', reason: '', results } as unknown as EventsResponse;
    };
    runtime = await ExamRuntime.start(api, INFO, session());
    await settle();
    expect(runtime.store.get().lock).toBeNull();

    loseAndRegainFocus(signal);
    await settle();
    expect(runtime.store.get().lock).toBe('focus'); // locked while the report is unanswered

    await vi.advanceTimersByTimeAsync(3500); // the queue is sent again
    expect(eventBatches.length).toBeGreaterThanOrEqual(2);
    expect(runtime.store.get().lock).toBeNull();
  });

  it('releases the editor after a focus loss when the server refuses the report outright', async () => {
    vi.useFakeTimers();
    const { signal } = installBridge();
    const { api, state } = fakeServer();
    state.answerEvents = () => {
      throw new ApiError(422, 'VALIDATION_ERROR', 'The request is not valid.');
    };
    runtime = await ExamRuntime.start(api, INFO, session());
    await settle();

    loseAndRegainFocus(signal);
    await settle();

    expect(runtime.store.get().lock).toBeNull(); // nothing is left to wait for
  });

  it('keeps the editor locked while the report of a focus loss has not reached the server', async () => {
    vi.useFakeTimers();
    const { signal } = installBridge();
    const { api, state } = fakeServer();
    state.answerEvents = () => {
      throw new ApiError(0, 'NETWORK_ERROR', 'The examination server could not be reached.');
    };
    runtime = await ExamRuntime.start(api, INFO, session());
    await settle();

    loseAndRegainFocus(signal);
    await vi.advanceTimersByTimeAsync(3500);

    expect(runtime.store.get().lock).toBe('focus');
  });
});
