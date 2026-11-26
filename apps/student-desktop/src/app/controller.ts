/**
 * Application flow before and after the examination itself:
 * server address -> sign-in -> access code -> preflight -> notice -> waiting room -> examination -> receipt.
 *
 * The phase shown always follows the session state the server reports.
 */

import type { AuthConfig, PreflightReportItem, PreflightResult, SessionState, SessionView, UserInfo } from '@securec/shared-types';
import { isStarted, isTerminal } from '@securec/shared-types';

import type { AppInfo } from '../../electron/channels';
import { installPasteGuard } from '../../security/pasteGuard';
import { ApiClient, ApiError } from '../api/client';
import { ExamApi } from '../exam/examApi';
import { ExamRuntime } from '../exam/runtime';
import { bridge } from '../lib/bridge';
import { Store } from '../lib/store';

export type Phase =
  | 'boot'
  | 'server'
  | 'login'
  | 'access'
  | 'preflight'
  | 'notice'
  | 'waiting'
  | 'exam'
  | 'left'
  | 'fatal';

export interface AppState {
  phase: Phase;
  info: AppInfo | null;
  authConfig: AuthConfig | null;
  user: UserInfo | null;
  session: SessionView | null;
  preflight: PreflightResult | null;
  runtime: ExamRuntime | null;
  busy: boolean;
  error: string;
  notice: string;
}

export function phaseForState(state: SessionState): Phase {
  if (state === 'WAITING_ROOM') return 'waiting';
  if (isStarted(state) || isTerminal(state)) return 'exam';
  return 'preflight';
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong.';
}

export class AppController {
  readonly store = new Store<AppState>({
    phase: 'boot',
    info: null,
    authConfig: null,
    user: null,
    session: null,
    preflight: null,
    runtime: null,
    busy: false,
    error: '',
    notice: '',
  });
  private api: ExamApi | null = null;
  private waitingTimer: ReturnType<typeof setInterval> | null = null;

  async boot(): Promise<void> {
    try {
      const info = await bridge().getAppInfo();
      this.store.set({
        info,
        notice: info.recoveredFromCrash
          ? 'The application restarted after a problem. Sign in again: your saved work is on this computer and on the server.'
          : '',
      });
      if (info.platform === 'unsupported') {
        this.store.set({ phase: 'fatal', error: 'This operating system is not supported. Ask about the supervised laboratory option.' });
        return;
      }
      if (!info.serverOrigin) {
        this.store.set({ phase: 'server' });
        return;
      }
      const client = new ApiClient(info.serverOrigin);
      client.onSignedOut = () => this.signedOut();
      this.api = new ExamApi(client);
      const authConfig = await this.api.authConfig().catch(() => null);
      this.store.set({ phase: 'login', authConfig });
    } catch (error) {
      this.store.set({ phase: 'fatal', error: message(error) });
    }
  }

  private requireApi(): ExamApi {
    if (!this.api) throw new Error('No examination server is configured.');
    return this.api;
  }

  private async guard<T>(action: () => Promise<T>): Promise<T | null> {
    this.store.set({ busy: true, error: '' });
    try {
      return await action();
    } catch (error) {
      this.store.set({ error: message(error) });
      return null;
    } finally {
      this.store.set({ busy: false });
    }
  }

  // ----- server and sign-in ------------------------------------------------

  async setServer(url: string): Promise<void> {
    await this.guard(async () => {
      const result = await bridge().setServerUrl({ url });
      // On success the main process reloads the page, which starts again from boot().
      if (!result.ok) throw new Error(result.reason);
    });
  }

  async signInWithCredential(identifier: string, credential: string): Promise<void> {
    await this.guard(async () => {
      const api = this.requireApi();
      const info = this.store.get().info as AppInfo;
      const tokens = await api.credentialLogin(identifier.trim(), credential.trim(), info.instanceId);
      api.client.setTokens(tokens);
      this.store.set({ user: tokens.user, phase: 'access' });
    });
  }

  async signInWithInstitution(): Promise<void> {
    await this.guard(async () => {
      const api = this.requireApi();
      const { code, codeVerifier } = await bridge().startOidc();
      const tokens = await api.oidcExchange(code, codeVerifier);
      if (!tokens.user.roles.includes('student')) {
        throw new Error('This application is for students. Staff use the web portal.');
      }
      api.client.setTokens(tokens);
      this.store.set({ user: tokens.user, phase: 'access' });
    });
  }

  private signedOut(): void {
    this.stopWaiting();
    this.store.get().runtime?.dispose();
    void bridge().leaveExamMode().catch(() => undefined);
    this.store.set({
      phase: 'login',
      user: null,
      session: null,
      runtime: null,
      preflight: null,
      error: 'Your sign-in has ended. Sign in again to continue; your saved work is kept.',
    });
  }

  // ----- joining and entry -------------------------------------------------

  async join(accessCode: string): Promise<void> {
    await this.guard(async () => {
      const api = this.requireApi();
      const info = this.store.get().info as AppInfo;
      const session = await api.join({
        access_code: accessCode.trim(),
        client_instance_id: info.instanceId,
        client_launch_id: info.launchId,
        platform: info.platform,
        os_version: info.osVersion.slice(0, 80),
        app_version: info.version,
      });
      await this.follow(session);
    });
  }

  /** Move to the phase that matches the session's state. */
  private async follow(session: SessionView): Promise<void> {
    this.store.set({ session });
    const phase = phaseForState(session.state);
    if (phase === 'exam') {
      await this.startExam(session);
      return;
    }
    if (phase === 'waiting') {
      this.store.set({ phase: 'waiting' });
      this.startWaiting();
      return;
    }
    this.stopWaiting();
    this.store.set({ phase: 'preflight', preflight: null });
    // Start the checks once the step that brought us here has finished.
    setTimeout(() => {
      if (this.store.get().phase === 'preflight' && !this.store.get().preflight) void this.runPreflight();
    }, 0);
  }

  /** Run every check: the ones the main process performs, plus the three only the page can do. */
  async runPreflight(): Promise<void> {
    await this.guard(async () => {
      const api = this.requireApi();
      const session = this.store.get().session as SessionView;
      const policy = session.policy;
      const fromMain = await bridge().runPreflight({ prohibitedCategories: policy.prohibited_categories, maxDisplays: policy.max_displays });
      const fromPage = await this.pageChecks(api);
      const result = await api.preflight(session.session_id, [...fromPage, ...fromMain]);
      this.store.set({ preflight: result, session: { ...session, state: result.state, preflight_passed: result.passed } });
    });
  }

  private async pageChecks(api: ExamApi): Promise<PreflightReportItem[]> {
    const items: PreflightReportItem[] = [];
    const sentAt = Date.now();
    try {
      const serverTime = await api.serverTime();
      const receivedAt = Date.now();
      const latency = receivedAt - sentAt;
      items.push({ key: 'server_connectivity', status: 'SUPPORTED_ACTIVE', detail: `The server answered in ${latency} ms.`, data: { latency_ms: latency } });
      const offset = Math.round((sentAt + receivedAt) / 2 - Date.parse(serverTime));
      items.push({
        key: 'clock_sync',
        status: 'SUPPORTED_ACTIVE', // the server judges the offset itself from the measurement
        detail: `This computer's clock differs from the server's by ${(Math.abs(offset) / 1000).toFixed(1)} s.`,
        data: { offset_ms: offset },
      });
    } catch {
      items.push({ key: 'server_connectivity', status: 'CONFIRMED_CONDITION', detail: 'The examination server could not be reached.', data: {} });
      items.push({ key: 'clock_sync', status: 'UNABLE_TO_VERIFY', detail: 'The server time could not be read.', data: {} });
    }
    items.push(pasteGuardSelfTest());
    return items;
  }

  async requestPreflightHelp(): Promise<void> {
    // Before the examination starts there is no monitored session to message from; tell the student what to do.
    this.store.set({ notice: 'Raise your hand and show this screen to an invigilator. They can grant a documented exception if one applies.' });
  }

  proceedToNotice(): void {
    if (this.store.get().preflight?.passed) this.store.set({ phase: 'notice', error: '' });
  }

  async acknowledgeAndEnter(): Promise<void> {
    await this.guard(async () => {
      const api = this.requireApi();
      const session = this.store.get().session as SessionView;
      await api.acknowledgePolicy(session.session_id);
      await this.follow(await api.enterWaitingRoom(session.session_id));
    });
  }

  // ----- waiting room ------------------------------------------------------

  private startWaiting(): void {
    this.stopWaiting();
    const poll = async () => {
      const api = this.api;
      const session = this.store.get().session;
      if (!api || !session || this.store.get().phase !== 'waiting') return;
      try {
        const info = this.store.get().info as AppInfo;
        // The heartbeat keeps the invigilator's view current and brings back the state.
        const view = await api.heartbeat(session.session_id, {
          client_instance_id: info.instanceId,
          client_time: new Date().toISOString(),
          current_question_id: null,
          active_edit_ms: 0,
          idle_ms: 0,
          unsynced_revisions: 0,
        });
        if (view.state !== session.state || view.exam_status !== session.exam_status) {
          await this.follow({ ...session, ...view });
        } else {
          this.store.set({ error: '' });
        }
      } catch (error) {
        if (error instanceof ApiError && error.isNetwork) {
          this.store.set({ error: 'Connection lost. Reconnecting. Stay on this screen.' });
        }
      }
    };
    this.waitingTimer = setInterval(() => void poll(), 3000);
    void poll();
  }

  private stopWaiting(): void {
    if (this.waitingTimer) clearInterval(this.waitingTimer);
    this.waitingTimer = null;
  }

  // ----- examination -------------------------------------------------------

  private async startExam(session: SessionView): Promise<void> {
    this.stopWaiting();
    const info = this.store.get().info as AppInfo;
    this.store.get().runtime?.dispose();
    const runtime = await ExamRuntime.start(this.requireApi(), info, session);
    this.store.set({ runtime, phase: 'exam', session });
  }

  /** Emergency exit was used: the examination window is released and re-entry needs authorisation. */
  async leaveExam(reason: string): Promise<void> {
    const runtime = this.store.get().runtime;
    if (runtime) {
      await runtime.emergencyExit(reason);
      runtime.dispose();
    }
    this.store.set({ phase: 'left', runtime: null });
  }

  /** After an emergency exit: ask to come back in. The server decides (an invigilator must approve). */
  async requestReentry(): Promise<void> {
    await this.guard(async () => {
      const session = this.store.get().session as SessionView;
      await this.follow(await this.requireApi().session(session.session_id));
    });
  }

  async quit(): Promise<void> {
    const api = this.api;
    const refresh = api?.client.refreshToken;
    if (api && refresh) await api.logout(refresh).catch(() => undefined);
    this.store.get().runtime?.dispose();
    await bridge().quit();
  }
}

/**
 * Prove that the paste guard is in effect by trying to paste into a throw-away
 * field. Reports a pass only if the attempt was actually cancelled.
 */
export function pasteGuardSelfTest(): PreflightReportItem {
  const probe = document.createElement('textarea');
  probe.setAttribute('aria-hidden', 'true');
  probe.style.position = 'fixed';
  probe.style.left = '-9999px';
  document.body.appendChild(probe);
  let blocked = 0;
  const guard = installPasteGuard(
    document,
    () => [{ element: probe, getCopyText: () => '', deleteSelection: () => undefined, insertText: (text) => { probe.value += text; }, isReadOnly: () => false }],
    { allowInternalClipboard: () => true, onBlocked: () => { blocked += 1; }, coalesceMs: 0 },
  );
  try {
    const transfer = new DataTransfer();
    transfer.setData('text/plain', 'securec-paste-probe');
    const paste = new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: transfer });
    probe.dispatchEvent(paste);
    const drop = new DragEvent('drop', { bubbles: true, cancelable: true });
    probe.dispatchEvent(drop);
    guard.dispose(); // flushes pending reports
    const ok = paste.defaultPrevented && drop.defaultPrevented && probe.value === '' && blocked >= 1;
    return ok
      ? { key: 'paste_guard', status: 'SUPPORTED_ACTIVE', detail: 'A test paste and a test drop were both blocked.', data: {} }
      : { key: 'paste_guard', status: 'CONFIRMED_CONDITION', detail: 'A test paste was not blocked. Restart the application.', data: {} };
  } catch {
    guard.dispose();
    return { key: 'paste_guard', status: 'UNABLE_TO_VERIFY', detail: 'The paste protection self-test could not run.', data: {} };
  } finally {
    probe.remove();
  }
}
