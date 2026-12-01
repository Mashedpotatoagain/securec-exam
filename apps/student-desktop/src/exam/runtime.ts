/**
 * The examination runtime: everything that happens between entering the
 * examination and leaving it.
 *
 * It owns the heartbeat, the countdown, autosave, the security-event queue,
 * the server socket and the response to state changes. React components read
 * its state through a store and call its methods; they contain no examination
 * logic of their own.
 *
 * The server decides. When this class learns the session's state from a
 * heartbeat, a socket message or a response, it follows it.
 */

import type {
  AnnouncementView,
  EventOutcome,
  EventsResponse,
  JobView,
  PaperQuestion,
  Receipt,
  SecurityEventReport,
  SessionSocketMessage,
  SessionState,
  SessionView,
} from '@securec/shared-types';
import { isStarted, isTerminal } from '@securec/shared-types';
import { backoffDelay, randomId, sha256Hex } from '@securec/shared-validation';

import type { AppInfo, ExamModeResult, SecuritySignal } from '../../electron/channels';
import { ApiError } from '../api/client';
import { SessionSocket, socketUrl } from '../api/socket';
import { bridge } from '../lib/bridge';
import { Store } from '../lib/store';
import { ActivityTracker } from './activity';
import { RevisionManager, type SaveStatus } from './autosave';
import { ServerClock } from './clock';
import { EventQueue, type NewEvent } from './eventQueue';
import type { ExamApi, IncidentRecord } from './examApi';
import { deriveLock, type LockReason } from './lock';

export interface Toast {
  id: number;
  kind: 'info' | 'warning' | 'error';
  text: string;
}

export interface Finished {
  state: SessionState;
  reason: string;
  receipt: Receipt | null;
}

export interface ExamState {
  session: SessionView;
  questions: PaperQuestion[];
  activeQuestionId: string;
  remainingSeconds: number | null;
  connection: 'online' | 'reconnecting' | 'offline';
  save: SaveStatus;
  lock: LockReason | null;
  job: JobView | null;
  jobBusy: boolean;
  jobError: string;
  stdin: Record<string, string>;
  announcements: AnnouncementView[];
  toast: Toast | null;
  /** A warning from the server that the student must acknowledge. */
  warning: { title: string; message: string } | null;
  examMode: ExamModeResult | null;
  submitError: string;
  finished: Finished | null;
  closeRequested: boolean;
  assistanceSent: boolean;
  timeAnnouncement: string;
}

const JOB_POLL_MS = 700;
const JOB_TIMEOUT_MS = 90_000;
const OFFLINE_AFTER_FAILURES = 3;

function retryable(error: unknown): boolean {
  return error instanceof ApiError && (error.isNetwork || error.status === 429 || error.status >= 500);
}

export class ExamRuntime {
  readonly store: Store<ExamState>;
  readonly revisions: RevisionManager;
  readonly activity = new ActivityTracker();
  private readonly clock = new ServerClock();
  private readonly events: EventQueue;
  private readonly socket: SessionSocket;
  private readonly sessionId: string;
  private disposed = false;
  private timers: ReturnType<typeof setInterval>[] = [];
  private heartbeatTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeatFailures = 0;
  private offlineSince: number | null = null;
  private focusAway = false;
  /**
   * Focus-loss reports the server has not dealt with yet, by event identifier. The editor stays
   * locked while any is outstanding. An entry leaves when its event leaves the queue, whatever
   * the server said about it (see `settleVerdicts`).
   */
  private readonly pendingVerdicts = new Set<string>();
  private timeUp = false;
  private submitting = false;
  private activeElsewhere = false;
  private toastId = 0;
  private idempotencyKey = randomId(32);
  private jobToken = 0;
  private unsubscribers: (() => void)[] = [];
  private announcedMinutes = new Set<number>();
  private lastAnnouncementAt: string | undefined;
  private finishing: Promise<void> | null = null;
  private enteringExamMode: Promise<void> | null = null;
  /** The session state most recently acted on by `applySessionState`. */
  private appliedState: SessionState;

  private constructor(
    private readonly api: ExamApi,
    private readonly info: AppInfo,
    session: SessionView,
    questions: PaperQuestion[],
  ) {
    this.sessionId = session.session_id;
    this.appliedState = session.state;
    this.revisions = new RevisionManager({
      saveLocal: (record) => bridge().recoverySave({ sessionId: this.sessionId, ...record }),
      markLocalAcknowledged: (questionId, revisionNo) =>
        bridge().recoveryMarkAcknowledged({ sessionId: this.sessionId, questionId, revisionNo }),
      upload: (items) => this.api.saveRevisions(this.sessionId, items),
      hash: sha256Hex,
      nowIso: () => new Date().toISOString(),
      isOnline: () => this.store.get().connection !== 'offline',
    });
    this.events = new EventQueue({
      send: (events) => this.api.sendEvents(this.sessionId, events),
      persist: (events) => bridge().eventQueueSave({ sessionId: this.sessionId, events }),
      onOutcome: (outcome, response) => this.handleOutcome(outcome, response),
      onSettled: (events) => this.settleVerdicts(events),
      nowIso: () => new Date().toISOString(),
      isRetryable: retryable,
    });
    this.socket = new SessionSocket({
      url: socketUrl(this.api.client.origin, this.sessionId),
      token: () => this.api.client.accessToken,
      onMessage: (message) => this.handleSocket(message),
    });
    const first = questions[0];
    this.store = new Store<ExamState>({
      session,
      questions,
      activeQuestionId: first?.id ?? '',
      remainingSeconds: session.remaining_seconds,
      connection: 'online',
      save: this.revisions.status(),
      lock: null,
      job: null,
      jobBusy: false,
      jobError: '',
      stdin: Object.fromEntries(questions.map((q) => [q.id, q.samples[0]?.stdin ?? ''])),
      announcements: [],
      toast: null,
      warning: null,
      examMode: null,
      submitError: '',
      finished: null,
      closeRequested: false,
      assistanceSent: false,
      timeAnnouncement: '',
    });
  }

  /** Load the paper and saved work, enter examination mode and start the loops. */
  static async start(api: ExamApi, info: AppInfo, session: SessionView): Promise<ExamRuntime> {
    const questions = await api.paper(session.session_id);
    const runtime = new ExamRuntime(api, info, session, questions);
    await runtime.restoreWork(questions);
    runtime.events.restore(await bridge().eventQueueLoad({ sessionId: session.session_id }).catch(() => []));
    // A session awaiting an invigilator's authorisation (after an emergency exit or a restart)
    // stays out of examination mode until it is approved; `applySessionState` enters it then.
    // Listen before asking for examination mode. What the main process finds while it enters
    // (a prohibited tool already running, a display too many) is reported during the entry; a
    // page that started listening only afterwards never heard it.
    runtime.listen();
    if (session.state === 'EXAM_ACTIVE' || session.state === 'EXAM_SUSPENDED' || session.state === 'TEMPORARILY_DISCONNECTED') {
      await runtime.enterExamMode();
    }
    runtime.begin();
    return runtime;
  }

  // ----- start-up ---------------------------------------------------------

  /**
   * Decide what each editor starts with: unsynchronised work found on this
   * computer wins over the server's copy, which wins over the starter code.
   */
  private async restoreWork(questions: PaperQuestion[]): Promise<void> {
    const [server, local] = await Promise.all([
      this.api.latestRevisions(this.sessionId).catch(() => []),
      bridge().recoveryLoad({ sessionId: this.sessionId }).catch(() => []),
    ]);
    for (const question of questions) {
      const onServer = server.find((r) => r.question_id === question.id);
      const onDisk = local.find((r) => r.questionId === question.id);
      const serverNo = onServer?.revision_no ?? 0;
      if (onDisk && !onDisk.acknowledged && onDisk.revisionNo > serverNo && onDisk.sha256 !== onServer?.sha256) {
        await this.revisions.init(question.id, {
          source: onDisk.source,
          lastRevisionNo: Math.max(serverNo, onDisk.revisionNo),
          synced: false,
          unsynced: { revisionNo: onDisk.revisionNo, createdAt: onDisk.createdAt },
        });
      } else if (onServer?.source !== undefined) {
        await this.revisions.init(question.id, {
          source: onServer.source,
          lastRevisionNo: Math.max(serverNo, onDisk?.revisionNo ?? 0),
          synced: true,
        });
      } else {
        // Starter code is the server's own text; it is not a revision until the student changes it.
        await this.revisions.init(question.id, { source: question.starter_code, lastRevisionNo: onDisk?.revisionNo ?? 0, synced: true });
      }
    }
  }

  /**
   * Ask the main process for examination mode. One request at a time: a heartbeat and a socket
   * message can both report an active session while the first request is still being applied.
   */
  private enterExamMode(): Promise<void> {
    if (this.enteringExamMode) return this.enteringExamMode;
    const attempt = this.requestExamMode().finally(() => {
      if (this.enteringExamMode === attempt) this.enteringExamMode = null;
    });
    this.enteringExamMode = attempt;
    return attempt;
  }

  private async requestExamMode(): Promise<void> {
    const policy = this.store.get().session.policy;
    const result = await bridge()
      .enterExamMode({
        sessionId: this.sessionId,
        contentProtection: policy.content_protection,
        focusConfirmMs: policy.focus_confirm_ms,
        recordForegroundProcess: policy.record_foreground_process,
        prohibitedCategories: policy.prohibited_categories,
        maxDisplays: policy.max_displays,
      })
      .catch(() => null);
    // An entry that did not take effect is shown as "Not active" and is tried again with the next
    // report of an active session; it is never recorded as if examination mode were in force.
    this.store.set({ examMode: result?.ok ? result : null });
  }

  /** Receive the main process's reports. Called once, before the first entry into examination mode. */
  private listen(): void {
    this.unsubscribers.push(bridge().onSecuritySignal((signal) => this.handleSignal(signal)));
  }

  private begin(): void {
    const policy = this.store.get().session.policy;
    this.unsubscribers.push(this.revisions.subscribe((save) => this.store.set({ save })));
    this.unsubscribers.push(this.api.client.onTokenChange(() => this.socket.reauthenticate()));
    this.socket.start();

    this.timers.push(setInterval(() => void this.revisions.saveLocal(), Math.max(500, policy.autosave_local_ms)));
    this.timers.push(
      setInterval(() => {
        if (this.revisions.pendingCount() > 0 && this.store.get().connection !== 'offline') void this.revisions.sync();
      }, Math.max(1000, policy.autosave_sync_ms)),
    );
    this.timers.push(setInterval(() => this.tick(), 500));
    this.timers.push(
      setInterval(() => {
        if (this.events.size > 0) void this.events.flush();
      }, 3000),
    );
    this.timers.push(setInterval(() => void this.refreshAnnouncements(), 30_000));

    void this.heartbeat();
    void this.refreshAnnouncements();
    void this.events.flush();
    this.applySessionState(this.store.get().session.state, this.store.get().session.reason);
    this.recompute();
  }

  // ----- clock and connection ---------------------------------------------

  private scheduleHeartbeat(delayMs: number): void {
    if (this.disposed) return;
    if (this.heartbeatTimer) clearTimeout(this.heartbeatTimer);
    this.heartbeatTimer = setTimeout(() => void this.heartbeat(), delayMs);
  }

  private async heartbeat(): Promise<void> {
    if (this.disposed || this.store.get().finished) return;
    const state = this.store.get();
    const intervalMs = Math.max(2, state.session.policy.heartbeat_interval_s) * 1000;
    const activeMs = this.activity.takeActiveMs();
    const sentAt = performance.now();
    try {
      const view = await this.api.heartbeat(this.sessionId, {
        client_instance_id: this.info.instanceId,
        client_time: new Date().toISOString(),
        current_question_id: state.activeQuestionId || null,
        active_edit_ms: activeMs,
        idle_ms: this.activity.idleMs(),
        unsynced_revisions: this.revisions.pendingCount(),
      });
      // The session may have ended while this request was on its way; its answer is then out of date.
      if (this.disposed || this.finishing || this.store.get().finished) return;
      this.clock.sync(view.server_time, sentAt, performance.now());
      const wasOffline = this.store.get().connection !== 'online';
      this.heartbeatFailures = 0;
      this.offlineSince = null;
      this.activeElsewhere = false;
      this.store.set((s) => ({
        connection: 'online',
        session: { ...s.session, ...view },
      }));
      this.applySessionState(view.state, view.reason);
      if (wasOffline) {
        // Back online: deliver whatever accumulated.
        void this.revisions.sync();
        void this.events.flush();
      }
      this.scheduleHeartbeat(intervalMs);
    } catch (error) {
      this.activity.restoreActiveMs(activeMs);
      if (error instanceof ApiError && error.code === 'SESSION_ACTIVE_ELSEWHERE') {
        this.activeElsewhere = true;
        this.scheduleHeartbeat(intervalMs);
      } else if (error instanceof ApiError && !retryable(error)) {
        // The server answered but refused (for example the sign-in ended). Keep trying at the normal pace.
        this.scheduleHeartbeat(intervalMs);
      } else {
        this.heartbeatFailures += 1;
        if (this.offlineSince === null) this.offlineSince = performance.now();
        this.store.set({ connection: this.heartbeatFailures >= OFFLINE_AFTER_FAILURES ? 'offline' : 'reconnecting' });
        // Reconnect with exponential backoff, never slower than the heartbeat interval.
        this.scheduleHeartbeat(Math.min(intervalMs, backoffDelay(this.heartbeatFailures - 1, 1000, intervalMs)));
      }
    }
    this.recompute();
  }

  private tick(): void {
    const state = this.store.get();
    if (state.finished) return;
    if (state.session.exam_status === 'PAUSED') return; // the clock stands still while paused
    const remaining = this.clock.remainingSeconds(state.session.deadline_at);
    if (remaining === null) return;
    if (remaining !== state.remainingSeconds) this.store.set({ remainingSeconds: remaining });
    for (const minutes of [10, 5, 1]) {
      if (remaining <= minutes * 60 && remaining > minutes * 60 - 5 && !this.announcedMinutes.has(minutes)) {
        this.announcedMinutes.add(minutes);
        this.store.set({ timeAnnouncement: `${minutes} minute${minutes === 1 ? '' : 's'} remaining` });
      }
    }
    if (remaining === 0 && !this.timeUp && state.session.state === 'EXAM_ACTIVE') {
      this.timeUp = true;
      this.recompute();
      // Send the last edits at once. The server accepts them within its short grace
      // period and otherwise finalises what it already holds.
      void this.submitFinal(true);
    }
  }

  private recompute(): void {
    const state = this.store.get();
    const policy = state.session.policy;
    const offlineSeconds = this.offlineSince === null ? 0 : (performance.now() - this.offlineSince) / 1000;
    const lock = deriveLock({
      sessionState: state.session.state,
      examStatus: state.session.exam_status,
      submitting: this.submitting,
      timeUp: this.timeUp,
      focusAway: this.focusAway || this.pendingVerdicts.size > 0,
      connection: state.connection,
      connectivityMode: policy.connectivity_mode,
      offlineSeconds,
      offlineGraceSeconds: policy.offline_grace_seconds,
      activeElsewhere: this.activeElsewhere,
    });
    this.store.set({ lock });
  }

  // ----- server state -----------------------------------------------------

  private applySessionState(next: SessionState, reason: string): void {
    // The end is final here. A late answer to a request made before the session ended (a
    // heartbeat or an event report overtaken by the submission) must not revive the session
    // and bring examination mode back after the student has been told it is over.
    if (!isTerminal(next) && (this.finishing !== null || this.store.get().finished !== null)) return;
    const current = this.store.get().session;
    if (current.state !== next || current.reason !== reason) {
      this.store.set((s) => ({ session: { ...s.session, state: next, reason } }));
    }
    if (isTerminal(next)) {
      void this.finish(next, reason);
      return;
    }
    if (next === 'EXAM_ACTIVE' && this.store.get().examMode === null && !this.disposed) {
      void this.enterExamMode();
    }
    // Compared with the state last applied here, not with the store: a heartbeat answer has
    // already been merged into the store by the time this runs.
    const before = this.appliedState;
    this.appliedState = next;
    if (next === 'EXAM_ACTIVE' && before !== 'EXAM_ACTIVE' && !this.disposed) {
      // Back from a suspension or an authorised recovery: anything the server took only as a held
      // copy meanwhile (work recovered after a crash, typically) is offered again so that it counts.
      void this.revisions.reofferHeld().then((offered) => {
        if (offered > 0 && !this.disposed) void this.revisions.sync();
      });
    }
    this.recompute();
  }

  private handleSocket(message: SessionSocketMessage): void {
    switch (message.type) {
      case 'ready':
        this.applySessionState(message.state, message.reason);
        break;
      case 'session_state':
        if (message.state === 'REFRESH') void this.heartbeat();
        else this.applySessionState(message.state, message.reason);
        break;
      case 'exam_state':
        this.store.set((s) => ({ session: { ...s.session, exam_status: message.status } }));
        void this.heartbeat();
        break;
      case 'deadline':
        this.store.set((s) => ({ session: { ...s.session, deadline_at: message.deadline_at } }));
        this.toast('info', 'Your examination time has been updated.');
        break;
      case 'announcement':
        this.addAnnouncements([message]);
        break;
      case 'enforcement':
        if (message.message) this.store.set({ warning: { title: 'Examination notice', message: message.message } });
        this.applySessionState(message.state, this.store.get().session.reason);
        break;
      case 'job':
        if (this.store.get().job?.job_id === message.job_id) void this.pollJobOnce(message.job_id, this.jobToken);
        break;
      case 'assistance':
        this.toast('info', message.response ? `Invigilator: ${message.response}` : 'An invigilator has seen your request.');
        break;
      default:
        break;
    }
    this.recompute();
  }

  private handleOutcome(outcome: EventOutcome, response: EventsResponse): void {
    if (outcome.message && !outcome.duplicate) {
      this.store.set({ warning: { title: 'Examination notice', message: outcome.message } });
    }
    this.applySessionState(response.state, response.reason);
  }

  /**
   * Events that have left the queue no longer hold the editor locked.
   *
   * This is deliberately not tied to the outcome the server returns. An event the server had
   * already recorded (its first answer was lost and the report was sent again) comes back as a
   * duplicate with no category, and an event the server refuses comes back with no outcome at
   * all. Counting outcomes by category left the editor locked for good in both cases.
   */
  private settleVerdicts(events: readonly SecurityEventReport[]): void {
    let changed = false;
    for (const event of events) {
      if (this.pendingVerdicts.delete(event.client_event_id)) changed = true;
    }
    if (changed) this.recompute();
  }

  private async finish(state: SessionState, reason: string): Promise<void> {
    if (this.finishing) return this.finishing;
    this.finishing = (async () => {
      this.stopLoops();
      let receipt: Receipt | null = this.store.get().finished?.receipt ?? null;
      if (!receipt && (state === 'SUBMITTED' || state === 'AUTO_SUBMITTED' || state === 'AUTO_FINALIZED')) {
        for (let attempt = 0; attempt < 5 && !receipt; attempt += 1) {
          receipt = await this.api.receipt(this.sessionId).catch(() => null);
          if (!receipt) await new Promise((resolve) => setTimeout(resolve, backoffDelay(attempt)));
        }
      }
      // Monitoring ends here: release the window and stop every detector.
      await bridge().leaveExamMode().catch(() => undefined);
      // Work written after the server stopped accepting it stays on disk for a possible
      // staff-authorised recovery. Otherwise the local copy is no longer needed.
      if (receipt && this.revisions.pendingCount() === 0) {
        await bridge().recoveryClear({ sessionId: this.sessionId }).catch(() => undefined);
      }
      this.store.set({ finished: { state, reason: receipt?.finalization_reason ?? reason, receipt }, lock: null, examMode: null });
    })();
    return this.finishing;
  }

  // ----- security signals -------------------------------------------------

  /** Queue an event for the server. Returns its identifier, or null when the session is over. */
  private report(event: NewEvent): string | null {
    if (this.store.get().finished) return null;
    const id = this.events.enqueue(event);
    void this.events.flush();
    return id;
  }

  private handleSignal(signal: SecuritySignal): void {
    if (this.disposed || this.store.get().finished) return;
    const state = this.store.get();
    switch (signal.type) {
      case 'focus-lost':
        this.focusAway = true;
        // Preserve the latest work before anything else happens.
        void this.revisions.flush();
        break;
      case 'focus-verdict': {
        const id = this.report({
          category: signal.category,
          confidence: signal.confidence,
          detection_source: 'desktop:focus-monitor',
          capability_status: signal.probeStatus,
          question_id: state.activeQuestionId || undefined,
          details: {
            classification: signal.classification,
            user_initiated: signal.userInitiated,
            duration_ms: signal.durationMs,
            ...(signal.process ? { process: signal.process } : {}),
          },
        });
        if (id) this.pendingVerdicts.add(id);
        break;
      }
      case 'focus-restored':
        this.focusAway = false;
        this.report({
          category: 'EXAM_FOCUS_RESTORED',
          confidence: 'CONFIRMED',
          detection_source: 'desktop:focus-monitor',
          details: { duration_ms: signal.durationMs },
        });
        break;
      case 'display-changed':
        if (signal.displayCount > state.session.policy.max_displays) {
          this.report({
            category: 'DISPLAY_CONFIGURATION_CHANGED',
            confidence: 'CONFIRMED',
            detection_source: 'desktop:display-monitor',
            details: { display_count: signal.displayCount, permitted: state.session.policy.max_displays },
          });
        }
        break;
      case 'runtime-finding':
        this.report({
          category: signal.check === 'remote_access' ? 'REMOTE_ACCESS_INDICATOR' : 'PROHIBITED_APPLICATION_INDICATOR',
          // A running program is an indicator, not proof that a session is in progress.
          confidence: 'MEDIUM',
          detection_source: 'desktop:process-check',
          capability_status: signal.status,
          details: { matched: signal.matched, reason: signal.detail },
        });
        break;
      case 'power':
        if (signal.event === 'resume') {
          this.report({ category: 'SYSTEM_RESUME', confidence: 'CONFIRMED', detection_source: 'desktop:power-monitor', details: {} });
          void this.heartbeat();
        }
        break;
      case 'close-requested':
        this.store.set({ closeRequested: true });
        break;
      case 'exam-mode-released':
        this.store.set({ examMode: null });
        break;
    }
    this.recompute();
  }

  /** The student clicked back into the locked examination. */
  acknowledgeFocusReturn(): void {
    if (document.hasFocus()) {
      this.focusAway = false;
      this.recompute();
    }
  }

  /** A paste or drop was blocked by the editor guard. */
  reportBlockedPaste(info: { mechanism: string; length: number | null; repeatCount: number; target: string }): void {
    this.toast('warning', 'Pasting from outside the examination is not allowed. The paste was blocked.');
    this.report({
      category: 'EXTERNAL_PASTE_BLOCKED',
      confidence: 'CONFIRMED',
      detection_source: 'editor:paste-guard',
      question_id: this.store.get().activeQuestionId || undefined,
      details: {
        mechanism: info.mechanism,
        blocked: true,
        length: info.length,
        repeat_count: info.repeatCount,
        target: info.target,
      },
    });
  }

  reportUnusualEdit(questionId: string, edit: { kind: string; insertedChars: number; removedChars: number }): void {
    this.report({
      category: 'UNUSUAL_CODE_INSERTION',
      confidence: 'LOW',
      detection_source: 'editor:insertion-monitor',
      question_id: questionId,
      details: { kind: edit.kind, inserted_chars: edit.insertedChars, removed_chars: edit.removedChars },
    });
  }

  // ----- editing ----------------------------------------------------------

  setActiveQuestion(questionId: string): void {
    if (this.store.get().questions.some((q) => q.id === questionId)) {
      this.store.set({ activeQuestionId: questionId, job: null, jobError: '' });
      this.activity.noteInterfaceInteraction();
    }
  }

  onSourceChange(questionId: string, source: string): void {
    this.revisions.setSource(questionId, source);
    this.activity.noteEditorInteraction();
  }

  setStdin(questionId: string, value: string): void {
    this.store.set((s) => ({ stdin: { ...s.stdin, [questionId]: value } }));
  }

  async save(): Promise<void> {
    const synced = await this.revisions.flush();
    this.toast(synced ? 'info' : 'warning', synced ? 'Saved.' : 'Saved on this computer. It will be sent when the connection returns.');
  }

  // ----- compile and run --------------------------------------------------

  async execute(mode: 'COMPILE' | 'CUSTOM' | 'SAMPLES'): Promise<void> {
    const state = this.store.get();
    const questionId = state.activeQuestionId;
    if (state.lock || state.jobBusy || !questionId) return;
    const token = ++this.jobToken;
    this.store.set({ jobBusy: true, jobError: '', job: null });
    try {
      const snapshot = await this.revisions.snapshot(questionId);
      if (!snapshot) throw new Error('Nothing to run.');
      const base = {
        session_id: this.sessionId,
        question_id: questionId,
        source: snapshot.source,
        revision_no: snapshot.revision_no,
        client_request_id: randomId(24),
      };
      const job =
        mode === 'COMPILE'
          ? await this.api.compile(base)
          : await this.api.run({ ...base, stdin: mode === 'CUSTOM' ? (state.stdin[questionId] ?? '') : '', mode });
      // The server saves the source before queueing, so it is synchronised now.
      await this.revisions.confirmSynced(questionId, snapshot.revision_no, snapshot.sha256);
      if (token !== this.jobToken) return;
      this.store.set({ job });
      await this.waitForJob(job.job_id, token);
    } catch (error) {
      if (token !== this.jobToken) return;
      let message = error instanceof Error ? error.message : 'The request failed.';
      if (error instanceof ApiError && error.code === 'JOB_IN_PROGRESS') {
        message = 'A compile or run is already in progress.';
      } else if (error instanceof ApiError && (error.code === 'EXECUTION_UNAVAILABLE' || error.code === 'EXECUTION_BUSY')) {
        // The server saved the code before refusing to queue the job.
        const snapshot = await this.revisions.snapshot(questionId);
        if (snapshot) await this.revisions.confirmSynced(questionId, snapshot.revision_no, snapshot.sha256);
      } else if (error instanceof ApiError && error.isNetwork) {
        message = 'Compiling needs a connection to the examination server. Your code is saved on this computer.';
      }
      this.store.set({ jobError: message });
    } finally {
      if (token === this.jobToken) this.store.set({ jobBusy: false });
    }
  }

  private async pollJobOnce(jobId: string, token: number): Promise<JobView | null> {
    const job = await this.api.job(jobId).catch(() => null);
    if (job && token === this.jobToken) this.store.set({ job });
    return job;
  }

  private async waitForJob(jobId: string, token: number): Promise<void> {
    const started = performance.now();
    while (!this.disposed && token === this.jobToken) {
      const job = await this.pollJobOnce(jobId, token);
      if (job && job.status !== 'QUEUED' && job.status !== 'RUNNING') return;
      if (performance.now() - started > JOB_TIMEOUT_MS) {
        this.store.set({ jobError: 'The compile service did not answer in time. Your code is saved; try again.' });
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
    }
  }

  async stopExecution(): Promise<void> {
    const job = this.store.get().job;
    if (job && (job.status === 'QUEUED' || job.status === 'RUNNING')) {
      const updated = await this.api.cancelJob(job.job_id).catch(() => null);
      if (updated) this.store.set({ job: updated });
    }
  }

  // ----- submission -------------------------------------------------------

  async markQuestion(questionId: string, status: 'IN_PROGRESS' | 'SUBMITTED'): Promise<void> {
    await this.revisions.flush();
    try {
      const all = await this.api.setQuestionStatus(this.sessionId, questionId, status);
      this.store.set((s) => ({
        questions: s.questions.map((q) => ({ ...q, status: (all[q.id] as PaperQuestion['status']) ?? q.status })),
      }));
      this.toast('info', status === 'SUBMITTED' ? 'Question marked as submitted. You can still change it until the final submission.' : 'Question reopened.');
    } catch (error) {
      this.toast('error', error instanceof Error ? error.message : 'Could not update the question.');
    }
  }

  /**
   * Final submission. The examination counts as submitted only when the server
   * returns a receipt; until then this keeps trying and says so.
   */
  async submitFinal(automatic = false): Promise<void> {
    if (this.submitting || this.store.get().finished) return;
    this.submitting = true;
    this.store.set({ submitError: '' });
    this.recompute();
    let attempt = 0;
    try {
      const sources = await this.revisions.finalSources();
      for (;;) {
        if (this.disposed || this.store.get().finished) return;
        try {
          const { receipt } = await this.api.submit(this.sessionId, this.idempotencyKey, sources);
          this.store.set((s) => ({ finished: { state: receipt.status, reason: receipt.finalization_reason ?? '', receipt }, session: { ...s.session, state: receipt.status } }));
          for (const item of sources) await this.revisions.confirmSynced(item.question_id, item.revision_no, item.sha256);
          await this.finish(receipt.status, receipt.finalization_reason ?? '');
          return;
        } catch (error) {
          if (!retryable(error)) {
            this.store.set({ submitError: error instanceof Error ? error.message : 'The submission was not accepted.' });
            if (error instanceof ApiError && error.code === 'NOT_SUBMITTABLE') void this.heartbeat();
            return;
          }
          attempt += 1;
          this.store.set({
            submitError: automatic
              ? 'Time is up. Waiting for the connection to submit your work. It is saved on this computer.'
              : 'Not submitted yet: the server could not be reached. Retrying. Your work is saved on this computer.',
          });
          await new Promise((resolve) => setTimeout(resolve, backoffDelay(Math.min(attempt, 5))));
        }
      }
    } finally {
      this.submitting = false;
      this.recompute();
    }
  }

  // ----- help and exit ----------------------------------------------------

  async requestAssistance(message: string): Promise<boolean> {
    try {
      await this.api.requestAssistance(this.sessionId, message);
      this.store.set({ assistanceSent: true });
      this.toast('info', 'An invigilator has been notified.');
      return true;
    } catch (error) {
      this.toast('error', error instanceof Error ? error.message : 'The request could not be sent. Raise your hand.');
      return false;
    }
  }

  /** Incidents recorded against this session, for the student to read. */
  incidentRecords(): Promise<IncidentRecord[]> {
    return this.api.incidents(this.sessionId);
  }

  /** Put the student's objection on record with an incident. Available after the examination too. */
  contestIncident(incidentId: string, statement: string): Promise<void> {
    return this.api.contestIncident(this.sessionId, incidentId, statement);
  }

  dismissCloseRequest(): void {
    this.store.set({ closeRequested: false });
  }

  /**
   * Emergency exit. Saves, tells the server if it can be reached, and releases
   * the examination window whatever happens. It never leaves the student stuck.
   */
  async emergencyExit(reason: string): Promise<void> {
    try {
      await Promise.race([this.revisions.flush(), new Promise((resolve) => setTimeout(resolve, 4000))]);
      await this.api.emergencyExit(this.sessionId, reason).catch(() => undefined);
    } finally {
      this.stopLoops();
      await bridge().leaveExamMode().catch(() => undefined);
      this.store.set({ examMode: null, closeRequested: false });
    }
  }

  // ----- small things -----------------------------------------------------

  private addAnnouncements(items: AnnouncementView[]): void {
    const known = new Set(this.store.get().announcements.map((a) => a.id));
    const fresh = items.filter((item) => !known.has(item.id));
    if (fresh.length === 0) return;
    this.store.set((s) => ({ announcements: [...s.announcements, ...fresh] }));
    const latest = fresh[fresh.length - 1];
    if (latest) {
      this.lastAnnouncementAt = latest.created_at;
      if (latest.kind === 'WARNING') this.store.set({ warning: { title: 'Message from the invigilator', message: latest.body } });
      else this.toast('info', `${latest.kind === 'MESSAGE' ? 'Invigilator' : 'Announcement'}: ${latest.body}`);
    }
  }

  private async refreshAnnouncements(): Promise<void> {
    if (this.disposed || this.store.get().connection === 'offline') return;
    const items = await this.api.announcements(this.sessionId, this.lastAnnouncementAt).catch(() => null);
    if (items) this.addAnnouncements(items);
  }

  toast(kind: Toast['kind'], text: string): void {
    this.toastId += 1;
    this.store.set({ toast: { id: this.toastId, kind, text } });
  }

  dismissToast(): void {
    this.store.set({ toast: null });
  }

  dismissWarning(): void {
    this.store.set({ warning: null });
  }

  private stopLoops(): void {
    for (const timer of this.timers.splice(0)) clearInterval(timer);
    if (this.heartbeatTimer) clearTimeout(this.heartbeatTimer);
    this.heartbeatTimer = null;
    for (const unsubscribe of this.unsubscribers.splice(0)) unsubscribe();
    this.socket.stop();
    this.jobToken += 1;
  }

  dispose(): void {
    this.disposed = true;
    this.stopLoops();
  }

  get started(): boolean {
    return isStarted(this.store.get().session.state);
  }
}
