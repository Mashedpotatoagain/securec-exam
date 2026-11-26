/**
 * Examination mode: the restricted window and the detectors that run with it.
 *
 * Entering applies restrictions to this application's own window and starts
 * the focus, display, power and prohibited-application observers. Leaving
 * reverses every one of them. Nothing is installed, no operating-system
 * setting is changed, and no observer runs outside examination mode.
 *
 * Release is unconditional: `leave()` is called on final submission, on
 * emergency exit, when the window's process crashes or hangs, and on quit, so
 * a fault can never leave the student locked in a full-screen window.
 */

import type { BrowserWindow } from 'electron';
import { powerMonitor, screen } from 'electron';

import type { CapabilityStatus } from '@securec/shared-types';

import { matchProhibited, REMOTE_CATEGORIES, SHARING_CATEGORIES, summariseMatches } from '../platform/processes';
import type { ForegroundProbe, ForegroundSample, PlatformAdapter } from '../platform/types';
import {
  classifyFocusLoss,
  DEFAULT_DWELL_MS,
  type FocusVerdict,
  HINT_WINDOW_MS,
  MAX_WATCH_MS,
  nextSampleDelay,
  type SwitchHint,
} from '../security/focusClassifier';
import type { ExamModeResult, SecuritySignal } from './channels';

export interface ExamModeOptions {
  contentProtection: boolean;
  focusConfirmMs: number;
  recordForegroundProcess: boolean;
  prohibitedCategories: string[];
  maxDisplays: number;
}

const RUNTIME_SCAN_MS = 20_000;
const POWER_WINDOW_MS = 2_500;

export class ExamMode {
  private active = false;
  private options: ExamModeOptions | null = null;
  private probe: ForegroundProbe | null = null;
  private lossId = 0;
  private lostAt = 0;
  private samples: ForegroundSample[] = [];
  private timers: ReturnType<typeof setTimeout>[] = [];
  private verdictSent = false;
  private lastLockAt = -Infinity;
  private lastSuspendAt = -Infinity;
  private lastSwitchKey: { hint: SwitchHint; at: number } | null = null;
  private scanTimer: ReturnType<typeof setInterval> | null = null;
  private knownMatches = new Set<string>();
  private lastDisplayCount = 0;
  private disposers: (() => void)[] = [];

  constructor(
    private readonly window: () => BrowserWindow | null,
    private readonly adapter: PlatformAdapter | null,
    private readonly send: (signal: SecuritySignal) => void,
    /** When true (automated tests), state is tracked but the real window is left alone. */
    private readonly dryRun: boolean,
  ) {}

  get isActive(): boolean {
    return this.active;
  }

  /** Whether this platform can exclude a window from screen capture. */
  static contentProtectionSupport(platform: NodeJS.Platform, windowsBuild: number | null): { status: CapabilityStatus; detail: string } {
    if (platform === 'win32') {
      return windowsBuild !== null && windowsBuild >= 19041
        ? { status: 'SUPPORTED_ACTIVE', detail: 'The examination window is excluded from screen capture.' }
        : { status: 'UNSUPPORTED', detail: 'Excluding a window from capture needs Windows 10 version 2004 or later.' };
    }
    if (platform === 'darwin') {
      return {
        status: 'SUPPORTED_ACTIVE',
        detail: 'The examination window is marked as not shareable. Some capture tools on recent macOS may still record it.',
      };
    }
    return { status: 'UNSUPPORTED', detail: 'This platform cannot exclude a window from screen capture.' };
  }

  async enter(options: ExamModeOptions, windowsBuild: number | null): Promise<ExamModeResult> {
    const win = this.window();
    if (!win) {
      return { ok: false, kiosk: false, simulated: this.dryRun, contentProtection: 'UNABLE_TO_VERIFY', foregroundDetection: 'UNABLE_TO_VERIFY', detail: 'No window.' };
    }
    if (this.active) this.leave('re-entering');
    this.options = options;
    this.active = true;
    this.knownMatches.clear();
    this.lastDisplayCount = screen.getAllDisplays().length;

    let protection = ExamMode.contentProtectionSupport(process.platform, windowsBuild);
    if (!options.contentProtection) {
      protection = { status: 'UNSUPPORTED', detail: 'Screen-capture protection is turned off for this examination.' };
    }

    if (!this.dryRun) {
      win.setContentProtection(options.contentProtection && protection.status === 'SUPPORTED_ACTIVE');
      win.setMinimizable(false);
      win.setMaximizable(false);
      win.setResizable(false);
      win.setFullScreenable(true);
      win.setAlwaysOnTop(true, 'screen-saver');
      win.setKiosk(true);
      win.focus();
    }
    // Asking for kiosk mode is not the same as being in it: check, and say so if it did not happen.
    const kiosk = this.dryRun ? false : await ExamMode.confirmKiosk(win);

    // Observers. Each registration records how to undo itself.
    const onBlur = () => this.handleBlur();
    const onFocus = () => this.handleFocus();
    win.on('blur', onBlur);
    win.on('focus', onFocus);
    this.disposers.push(() => {
      win.removeListener('blur', onBlur);
      win.removeListener('focus', onFocus);
    });

    const onInput = (_event: Electron.Event, input: Electron.Input) => {
      if (input.type !== 'keyDown') return;
      const key = input.key.toLowerCase();
      if (key === 'tab' && (input.alt || input.meta)) this.lastSwitchKey = { hint: 'task_switcher_key', at: Date.now() };
      else if (key === 'meta' || key === 'alt') {
        if (this.lastSwitchKey?.hint !== 'task_switcher_key' || Date.now() - this.lastSwitchKey.at > HINT_WINDOW_MS) {
          this.lastSwitchKey = { hint: 'system_key', at: Date.now() };
        }
      }
    };
    win.webContents.on('before-input-event', onInput);
    this.disposers.push(() => win.webContents.removeListener('before-input-event', onInput));

    const power = (event: 'lock' | 'unlock' | 'suspend' | 'resume') => () => {
      if (event === 'lock') this.lastLockAt = Date.now();
      if (event === 'suspend') this.lastSuspendAt = Date.now();
      this.send({ type: 'power', event });
    };
    const onLock = power('lock');
    const onUnlock = power('unlock');
    const onSuspend = power('suspend');
    const onResume = power('resume');
    powerMonitor.on('lock-screen', onLock);
    powerMonitor.on('unlock-screen', onUnlock);
    powerMonitor.on('suspend', onSuspend);
    powerMonitor.on('resume', onResume);
    this.disposers.push(() => {
      powerMonitor.removeListener('lock-screen', onLock);
      powerMonitor.removeListener('unlock-screen', onUnlock);
      powerMonitor.removeListener('suspend', onSuspend);
      powerMonitor.removeListener('resume', onResume);
    });

    const onDisplays = () => {
      const count = screen.getAllDisplays().length;
      if (count !== this.lastDisplayCount) {
        this.lastDisplayCount = count;
        this.send({ type: 'display-changed', displayCount: count });
      }
    };
    screen.on('display-added', onDisplays);
    screen.on('display-removed', onDisplays);
    this.disposers.push(() => {
      screen.removeListener('display-added', onDisplays);
      screen.removeListener('display-removed', onDisplays);
    });

    this.probe = this.adapter?.createForegroundProbe() ?? null;
    let foreground: CapabilityStatus = 'UNSUPPORTED';
    if (this.probe?.supported) {
      await this.probe.start().catch(() => undefined);
      foreground = this.probe.supported ? 'SUPPORTED_ACTIVE' : 'UNABLE_TO_VERIFY';
    }

    // Establish what is already running so only new arrivals are reported later.
    await this.scan(true);
    this.scanTimer = setInterval(() => void this.scan(false), RUNTIME_SCAN_MS);

    return {
      ok: true,
      kiosk,
      simulated: this.dryRun,
      contentProtection: protection.status,
      foregroundDetection: foreground,
      detail: this.dryRun
        ? 'Simulated for automated testing: the window was not changed.'
        : kiosk
          ? protection.detail
          : `The window could not be confirmed as full-screen. ${protection.detail}`,
    };
  }

  /** Wait briefly for the window to report kiosk mode; some platforms switch asynchronously. */
  static async confirmKiosk(win: Pick<BrowserWindow, 'isKiosk' | 'isDestroyed'>, waitMs = 2000, stepMs = 100): Promise<boolean> {
    for (let waited = 0; waited <= waitMs; waited += stepMs) {
      if (win.isDestroyed()) return false;
      if (win.isKiosk()) return true;
      await new Promise((resolve) => setTimeout(resolve, stepMs));
    }
    return false;
  }

  /** Release every restriction and stop every observer. Safe to call at any time. */
  leave(reason: string): void {
    const wasActive = this.active;
    this.active = false;
    for (const timer of this.timers.splice(0)) clearTimeout(timer);
    if (this.scanTimer) clearInterval(this.scanTimer);
    this.scanTimer = null;
    for (const dispose of this.disposers.splice(0)) {
      try {
        dispose();
      } catch {
        /* the window may already be gone */
      }
    }
    this.probe?.stop();
    this.probe = null;
    this.options = null;
    const win = this.window();
    if (win && !win.isDestroyed() && !this.dryRun) {
      try {
        win.setKiosk(false);
        win.setAlwaysOnTop(false);
        win.setContentProtection(false);
        win.setResizable(true);
        win.setMinimizable(true);
        win.setMaximizable(true);
        win.setClosable(true);
      } catch {
        /* best effort: releasing must never throw */
      }
    }
    if (wasActive) this.send({ type: 'exam-mode-released', reason });
  }

  // ----- focus -----------------------------------------------------------

  private handleBlur(): void {
    if (!this.active || !this.options) return;
    for (const timer of this.timers.splice(0)) clearTimeout(timer);
    this.lossId += 1;
    this.lostAt = Date.now();
    this.samples = [];
    this.verdictSent = false;
    const lossId = this.lossId;
    this.send({ type: 'focus-lost', lossId });
    this.scheduleTick(lossId, nextSampleDelay(0, this.options.focusConfirmMs));
  }

  private scheduleTick(lossId: number, delayMs: number): void {
    this.timers.push(setTimeout(() => void this.tick(lossId), delayMs));
  }

  private handleFocus(): void {
    if (!this.active || this.lostAt === 0) return;
    const lossId = this.lossId;
    const duration = Date.now() - this.lostAt;
    for (const timer of this.timers.splice(0)) clearTimeout(timer);
    // Focus is back: whatever has been observed so far decides the verdict.
    const verdict = this.decide(duration);
    if (verdict?.category) this.sendVerdict(lossId, verdict, duration);
    this.send({ type: 'focus-restored', lossId, durationMs: duration });
  }

  /** Take one foreground sample while focus is away and report once the verdict is final. */
  private async tick(lossId: number): Promise<void> {
    const options = this.options;
    if (!this.active || !options || lossId !== this.lossId || this.verdictSent) return;
    const probe = this.probe;
    if (probe?.supported) {
      const sample = await probe.sample().catch(() => ({ kind: 'unknown' as const, process: '' }));
      if (!this.active || lossId !== this.lossId || this.verdictSent) return;
      this.samples.push({ ...sample, atMs: Date.now() - this.lostAt });
    }
    const elapsed = Date.now() - this.lostAt;
    const verdict = this.decide(null);
    if (!verdict) return;
    if (verdict.final) {
      if (verdict.category) this.sendVerdict(lossId, verdict, elapsed);
      return;
    }
    if (elapsed >= MAX_WATCH_MS) {
      // Still unresolved after a long time: report it for review at less than confirmed confidence.
      this.sendVerdict(
        lossId,
        { ...verdict, category: verdict.category ?? 'EXAM_FOCUS_LOST', confidence: verdict.category ? verdict.confidence : 'HIGH', final: true },
        elapsed,
      );
      return;
    }
    this.scheduleTick(lossId, nextSampleDelay(elapsed, options.focusConfirmMs));
  }

  private decide(regainedAfterMs: number | null): FocusVerdict | null {
    const options = this.options;
    if (!options) return null;
    const hint: SwitchHint =
      this.lastSwitchKey && this.lostAt >= this.lastSwitchKey.at && this.lostAt - this.lastSwitchKey.at <= HINT_WINDOW_MS
        ? this.lastSwitchKey.hint
        : 'none';
    return classifyFocusLoss({
      samples: this.samples,
      probeSupported: Boolean(this.probe?.supported),
      screenLocked: Math.abs(this.lastLockAt - this.lostAt) <= POWER_WINDOW_MS,
      suspended: Math.abs(this.lastSuspendAt - this.lostAt) <= POWER_WINDOW_MS,
      regainedAfterMs,
      elapsedMs: regainedAfterMs ?? Date.now() - this.lostAt,
      hint,
      confirmMs: options.focusConfirmMs,
      dwellMs: DEFAULT_DWELL_MS,
    });
  }

  private sendVerdict(lossId: number, verdict: FocusVerdict, durationMs: number): void {
    if (this.verdictSent || !verdict.category || !this.options) return;
    this.verdictSent = true;
    this.send({
      type: 'focus-verdict',
      lossId,
      category: verdict.category,
      confidence: verdict.confidence,
      classification: verdict.classification,
      // The name of the other application is sent only if the examination policy says so.
      process: this.options.recordForegroundProcess ? verdict.process : '',
      userInitiated: verdict.userInitiated,
      durationMs,
      probeStatus: this.probe?.supported ? 'SUPPORTED_ACTIVE' : 'UNSUPPORTED',
    });
  }

  // ----- prohibited applications ------------------------------------------

  private async scan(baseline: boolean): Promise<void> {
    const options = this.options;
    if (!this.active || !options || !this.adapter) return;
    const names = await this.adapter.runningProcessNames().catch(() => null);
    if (!this.active || names === null) return;
    const wanted = new Set(options.prohibitedCategories);
    const groups: ['remote_access' | 'prohibited_apps', readonly string[], string][] = [
      ['remote_access', REMOTE_CATEGORIES.filter((c) => wanted.has(c)), 'remote-access'],
      ['prohibited_apps', SHARING_CATEGORIES.filter((c) => wanted.has(c)), 'screen-sharing or screen-capture'],
    ];
    for (const [check, categories, subject] of groups) {
      if (categories.length === 0) continue;
      const matches = matchProhibited(names, categories).filter((m) => m.kind !== 'service');
      const fresh = matches.filter((m) => !this.knownMatches.has(`${m.id}:${m.kind}`));
      for (const match of matches) this.knownMatches.add(`${match.id}:${match.kind}`);
      // What was already running at entry was dealt with by preflight; report only what appears afterwards.
      if (baseline || fresh.length === 0) continue;
      const summary = summariseMatches(fresh, subject);
      this.send({ type: 'runtime-finding', check, status: summary.status, detail: summary.detail, matched: fresh.map((m) => m.id) });
    }
  }
}
