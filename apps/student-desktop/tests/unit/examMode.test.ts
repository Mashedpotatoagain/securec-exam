/**
 * Examination mode against a stand-in window.
 *
 * These tests check which calls the application makes on its window and that every one of them
 * is undone. They say nothing about what the operating system then does with a real window:
 * full-screen kiosk mode, always-on-top and capture exclusion on real hardware are covered only
 * by the manual tests in docs/MANUAL_PLATFORM_TESTS.md.
 */

import { EventEmitter } from 'node:events';

import type { BrowserWindow } from 'electron';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { SecuritySignal } from '../../electron/channels';
import { ExamMode } from '../../electron/examMode';
import type { PlatformAdapter } from '../../platform/types';

// Electron's display list and power events do not exist outside Electron. The stand-ins count
// registrations, so a test can tell whether every observer was removed again.
const os = vi.hoisted(() => {
  const counts = { power: 0, display: 0 };
  /** How many displays the operating system reports; a test changes it. */
  const connected = { displays: 1 };
  return {
    counts,
    connected,
    powerMonitor: {
      on: () => {
        counts.power += 1;
      },
      removeListener: () => {
        counts.power -= 1;
      },
    },
    screen: {
      getAllDisplays: () => Array.from({ length: connected.displays }, () => ({})),
      getDisplayMatching: () => ({ bounds: { x: 0, y: 0, width: 1920, height: 1080 } }),
      on: () => {
        counts.display += 1;
      },
      removeListener: () => {
        counts.display -= 1;
      },
    },
  };
});
vi.mock('electron', () => ({ powerMonitor: os.powerMonitor, screen: os.screen }));

const OPTIONS = {
  contentProtection: true,
  focusConfirmMs: 1500,
  recordForegroundProcess: true,
  prohibitedCategories: ['remote_access', 'screen_sharing', 'screen_capture'],
  maxDisplays: 1,
};
const BUILD = 26200;
const RELEASE_STEPS = [
  'setKiosk(false)',
  'setAlwaysOnTop(false)',
  'setContentProtection(false)',
  'setResizable(true)',
  'setMinimizable(true)',
  'setMaximizable(true)',
  'setClosable(true)',
];

interface WindowOptions {
  /** The window accepts the request for kiosk mode but never enters it. */
  ignoresKiosk?: boolean;
  /** The window says it is in kiosk mode but stays at its old size, as a non-resizable window does on Windows. */
  staysSmall?: boolean;
  /** The window accepts the request for capture exclusion but does not report it as on. */
  ignoresProtection?: boolean;
}

function fakeWindow(options: WindowOptions = {}) {
  const events = new EventEmitter();
  const contents = new EventEmitter();
  const state = { kiosk: false, alwaysOnTop: false, protected: false, resizable: true, minimizable: true, maximizable: true, closable: true };
  const calls: string[] = [];
  /** Calls that throw from now on, written as they appear in `calls`, for example "setKiosk(false)". */
  const failing: string[] = [];
  const call = (name: string, apply: () => void) => {
    calls.push(name);
    if (failing.includes(name)) throw new Error(`${name} failed`);
    apply();
  };
  type Listener = (...args: unknown[]) => void;
  const win = {
    on: (event: string, listener: Listener) => events.on(event, listener),
    removeListener: (event: string, listener: Listener) => events.removeListener(event, listener),
    webContents: {
      on: (event: string, listener: Listener) => contents.on(event, listener),
      removeListener: (event: string, listener: Listener) => contents.removeListener(event, listener),
    },
    isDestroyed: () => false,
    isKiosk: () => state.kiosk,
    // As on Windows: a window that has been made non-resizable does not grow to the screen.
    getBounds: () =>
      state.kiosk && !options.staysSmall && state.resizable ? { x: 0, y: 0, width: 1920, height: 1080 } : { x: 0, y: 0, width: 1280, height: 820 },
    isContentProtected: () => state.protected,
    focus: () => undefined,
    setFullScreenable: () => undefined,
    setKiosk: (flag: boolean) =>
      call(`setKiosk(${flag})`, () => {
        state.kiosk = flag && !options.ignoresKiosk;
      }),
    setAlwaysOnTop: (flag: boolean) =>
      call(`setAlwaysOnTop(${flag})`, () => {
        state.alwaysOnTop = flag;
      }),
    setContentProtection: (flag: boolean) =>
      call(`setContentProtection(${flag})`, () => {
        state.protected = flag && !options.ignoresProtection;
      }),
    setResizable: (flag: boolean) =>
      call(`setResizable(${flag})`, () => {
        state.resizable = flag;
      }),
    setMinimizable: (flag: boolean) =>
      call(`setMinimizable(${flag})`, () => {
        state.minimizable = flag;
      }),
    setMaximizable: (flag: boolean) =>
      call(`setMaximizable(${flag})`, () => {
        state.maximizable = flag;
      }),
    setClosable: (flag: boolean) =>
      call(`setClosable(${flag})`, () => {
        state.closable = flag;
      }),
  };
  return {
    win: win as unknown as BrowserWindow,
    state,
    calls,
    failing,
    /** Observers still attached to the window. */
    observers: () => events.listenerCount('blur') + events.listenerCount('focus') + contents.listenerCount('before-input-event'),
    blurObservers: () => events.listenerCount('blur'),
  };
}

/** An adapter whose foreground probe finishes starting only when the test says so. */
function fakeAdapter(holdProbeStart = false) {
  const probes: { finishStarting: () => void; stop: ReturnType<typeof vi.fn> }[] = [];
  /** The names the operating system would list as running; a test changes it in place. */
  const running = ['explorer', 'code'];
  const adapter: PlatformAdapter = {
    platform: 'windows',
    describe: async () => 'Windows 11',
    operatingSystem: async () => ({ status: 'SUPPORTED_ACTIVE', detail: '' }),
    virtualMachine: async () => ({ status: 'SUPPORTED_ACTIVE', detail: '' }),
    remoteSession: async () => ({ status: 'SUPPORTED_ACTIVE', detail: '' }),
    runningProcessNames: async () => [...running],
    createForegroundProbe: () => {
      let finishStarting: () => void = () => undefined;
      const started = holdProbeStart
        ? new Promise<void>((resolve) => {
            finishStarting = resolve;
          })
        : Promise.resolve();
      const stop = vi.fn();
      probes.push({ finishStarting, stop });
      return { supported: true, unsupportedReason: '', start: () => started, sample: async () => ({ kind: 'self' as const, process: '' }), stop };
    },
  };
  return { adapter, probes, running };
}

function harness(windowOptions: WindowOptions = {}, config: { holdProbeStart?: boolean; dryRun?: boolean } = {}) {
  const window = fakeWindow(windowOptions);
  const { adapter, probes, running } = fakeAdapter(config.holdProbeStart);
  const signals: SecuritySignal[] = [];
  const mode = new ExamMode(() => window.win, adapter, (signal) => signals.push(signal), config.dryRun ?? false);
  return { mode, window, probes, signals, running };
}

/** Let everything that is ready to run, run. Works with real and with fake timers. */
async function settle(): Promise<void> {
  for (let i = 0; i < 50; i += 1) await Promise.resolve();
}

describe('examination mode on a window', () => {
  afterEach(() => {
    vi.useRealTimers();
    os.counts.power = 0;
    os.counts.display = 0;
    os.connected.displays = 1;
  });

  it('asks the window for kiosk mode on top of everything, and reports it only once the window confirms', async () => {
    const { mode, window } = harness();
    const result = await mode.enter(OPTIONS, BUILD);
    expect(result).toMatchObject({ ok: true, kiosk: true, simulated: false, foregroundDetection: 'SUPPORTED_ACTIVE' });
    expect(window.state).toMatchObject({ kiosk: true, alwaysOnTop: true, minimizable: false, maximizable: false });
    // Never made non-resizable: on Windows such a window does not grow to the screen.
    expect(window.calls).not.toContain('setResizable(false)');
    expect(mode.isActive).toBe(true);
    mode.leave('end of test');
  });

  it('does not take the word of the window for kiosk mode when it does not fill the screen', async () => {
    const { mode } = harness({ staysSmall: true });
    const result = await mode.enter(OPTIONS, BUILD);
    expect(result.ok).toBe(true);
    expect(result.kiosk).toBe(false);
    expect(result.detail).toContain('could not be confirmed as full-screen');
    mode.leave('end of test');
  });

  it('says so when the window does not go full screen', async () => {
    vi.useFakeTimers();
    const { mode } = harness({ ignoresKiosk: true });
    const pending = mode.enter(OPTIONS, BUILD);
    await vi.advanceTimersByTimeAsync(2500);
    const result = await pending;
    expect(result.ok).toBe(true); // the observers run; the student is told the window is not full screen
    expect(result.kiosk).toBe(false);
    expect(result.detail).toContain('could not be confirmed as full-screen');
    mode.leave('end of test');
  });

  it('releases every restriction and removes every observer when it leaves', async () => {
    const { mode, window, probes, signals } = harness();
    await mode.enter(OPTIONS, BUILD);
    expect(window.observers()).toBe(3);
    expect(os.counts).toEqual({ power: 4, display: 2 });

    mode.leave('final submission');

    expect(window.state).toEqual({ kiosk: false, alwaysOnTop: false, protected: false, resizable: true, minimizable: true, maximizable: true, closable: true });
    expect(window.observers()).toBe(0);
    expect(os.counts).toEqual({ power: 0, display: 0 });
    expect(probes[0]?.stop).toHaveBeenCalled();
    expect(mode.isActive).toBe(false);
    expect(signals.at(-1)).toEqual({ type: 'exam-mode-released', reason: 'final submission' });
  });

  it.each(['setKiosk(false)', 'setAlwaysOnTop(false)', 'setContentProtection(false)'])(
    'still releases the other restrictions when %s fails',
    async (broken) => {
      const { mode, window } = harness();
      await mode.enter(OPTIONS, BUILD);
      const before = { ...window.state };
      window.failing.push(broken);

      expect(() => mode.leave('emergency exit')).not.toThrow();

      // Every release was attempted, whichever one failed...
      for (const step of RELEASE_STEPS) expect(window.calls, step).toContain(step);
      // ...and only the one that failed is still in force.
      expect(window.state).toEqual({
        kiosk: broken === 'setKiosk(false)' ? before.kiosk : false,
        alwaysOnTop: broken === 'setAlwaysOnTop(false)' ? before.alwaysOnTop : false,
        protected: broken === 'setContentProtection(false)' ? before.protected : false,
        resizable: true,
        minimizable: true,
        maximizable: true,
        closable: true,
      });
    },
  );

  it('applies examination mode once when two requests to enter overlap', async () => {
    const { mode, window, probes } = harness({}, { holdProbeStart: true });
    // A heartbeat and a socket message both report an active session while the first entry is still under way.
    const first = mode.enter(OPTIONS, BUILD);
    await settle();
    const second = mode.enter(OPTIONS, BUILD);
    await settle();
    probes[0]?.finishStarting();
    const [a, b] = await Promise.all([first, second]);

    expect(a.ok).toBe(true);
    expect(b).toBe(a);
    expect(window.calls.filter((name) => name === 'setKiosk(true)')).toHaveLength(1);
    expect(window.calls).not.toContain('setKiosk(false)'); // the window was never released in between
    expect(probes).toHaveLength(1); // one foreground helper, not two
    expect(window.blurObservers()).toBe(1);
    expect(os.counts).toEqual({ power: 4, display: 2 });

    mode.leave('end of test');
    expect(window.observers()).toBe(0);
    expect(probes[0]?.stop).toHaveBeenCalled();
  });

  it('installs nothing more when it is released while entry is still waiting for the window', async () => {
    vi.useFakeTimers();
    const { mode, window, probes, signals } = harness({ ignoresKiosk: true });
    const pending = mode.enter(OPTIONS, BUILD); // waits for the window to report kiosk mode
    mode.leave('emergency exit');
    await vi.advanceTimersByTimeAsync(2500);
    const result = await pending;

    expect(result.ok).toBe(false);
    expect(result.detail).toContain('released before');
    expect(mode.isActive).toBe(false);
    expect(window.state).toMatchObject({ kiosk: false, alwaysOnTop: false, protected: false, resizable: true });
    expect(window.observers()).toBe(0);
    expect(os.counts).toEqual({ power: 0, display: 0 });
    expect(probes).toHaveLength(0); // no foreground helper was started after the release
    expect(vi.getTimerCount()).toBe(0); // and no periodic scan was left running
    expect(signals.filter((signal) => signal.type === 'exam-mode-released')).toHaveLength(1);
  });

  it('stops the foreground helper and the periodic scan when it is released while the helper is starting', async () => {
    vi.useFakeTimers();
    const { mode, window, probes } = harness({}, { holdProbeStart: true });
    const pending = mode.enter(OPTIONS, BUILD);
    await settle();
    expect(probes).toHaveLength(1);
    mode.leave('final submission');
    probes[0]?.finishStarting();
    const result = await pending;

    expect(result.ok).toBe(false);
    expect(probes[0]?.stop).toHaveBeenCalled();
    expect(window.observers()).toBe(0);
    expect(os.counts).toEqual({ power: 0, display: 0 });
    expect(vi.getTimerCount()).toBe(0);
  });

  it('enters again after a release', async () => {
    const { mode, window } = harness();
    await mode.enter(OPTIONS, BUILD);
    mode.leave('window stopped responding');
    const again = await mode.enter(OPTIONS, BUILD);
    expect(again.ok).toBe(true);
    expect(window.state.kiosk).toBe(true);
    expect(window.observers()).toBe(3);
    mode.leave('end of test');
  });

  it('does not request capture exclusion when the examination turns it off, and says so', async () => {
    const { mode, window } = harness();
    const result = await mode.enter({ ...OPTIONS, contentProtection: false }, BUILD);
    expect(window.calls).toContain('setContentProtection(false)');
    expect(window.calls).not.toContain('setContentProtection(true)');
    expect(result.contentProtection).toBe('UNSUPPORTED');
    mode.leave('end of test');
  });

  // Capture exclusion is requested only where the platform offers it (Windows and macOS).
  const support = ExamMode.contentProtectionSupport(process.platform, BUILD);

  it.runIf(support.requestable)('reports capture exclusion from what the window says, not from the request alone', async () => {
    const working = harness();
    const applied = await working.mode.enter(OPTIONS, BUILD);
    expect(working.window.calls).toContain('setContentProtection(true)');
    expect(applied.contentProtection).toBe(support.status);
    working.mode.leave('end of test');

    const silent = harness({ ignoresProtection: true });
    const unconfirmed = await silent.mode.enter(OPTIONS, BUILD);
    expect(unconfirmed.contentProtection).toBe('UNABLE_TO_VERIFY');
    expect(unconfirmed.detail).toContain('does not report it');
    silent.mode.leave('end of test');
  });

  it('leaves the real window alone in a dry run, which is how the automated end-to-end tests run', async () => {
    const { mode, window } = harness({}, { dryRun: true });
    const result = await mode.enter(OPTIONS, BUILD);
    expect(result).toMatchObject({ ok: true, kiosk: false, simulated: true });
    mode.leave('end of test');
    expect(window.calls).toEqual([]); // no kiosk, no always-on-top, no capture exclusion: nothing was exercised
  });
});

/**
 * What is there when examination mode is entered.
 *
 * The checks before the examination can be minutes old by the time it starts, and none run when
 * the examination is entered again after a restart. These tests are about what is reported at
 * entry; that the server then shows it to staff is the server's test.
 */
describe('what is already there when examination mode is entered', () => {
  afterEach(() => {
    vi.useRealTimers();
    os.counts.power = 0;
    os.counts.display = 0;
    os.connected.displays = 1;
  });

  const findings = (signals: SecuritySignal[]) =>
    signals.filter((s): s is Extract<SecuritySignal, { type: 'runtime-finding' }> => s.type === 'runtime-finding');
  const displays = (signals: SecuritySignal[]) =>
    signals.filter((s): s is Extract<SecuritySignal, { type: 'display-changed' }> => s.type === 'display-changed');

  it('reports a remote-access tool started after the checks and before the start', async () => {
    const { mode, signals, running } = harness();
    mode.notePreflight({ matches: [], displays: 1 }); // the checks saw nothing
    running.push('anydesk');
    await mode.enter(OPTIONS, BUILD);
    const [finding] = findings(signals);
    expect(findings(signals)).toHaveLength(1);
    expect(finding).toMatchObject({ check: 'remote_access', matched: ['anydesk'] });
    expect(finding?.detail).toContain('Already running when examination mode was entered');
    mode.leave('end of test');
  });

  it('reports what is running when no checks have run in this launch, as after a restart during the examination', async () => {
    const { mode, signals, running } = harness();
    running.push('obs64');
    await mode.enter(OPTIONS, BUILD);
    expect(findings(signals)).toMatchObject([{ check: 'prohibited_apps', matched: ['obs'] }]);
    mode.leave('end of test');
  });

  it('does not repeat what the checks already reported, but still reports what was started since', async () => {
    const { mode, signals, running } = harness();
    running.push('anydesk');
    mode.notePreflight({ matches: ['anydesk:application'], displays: 1 }); // reported by the checks; staff let the student in
    running.push('obs64');
    await mode.enter(OPTIONS, BUILD);
    expect(findings(signals)).toMatchObject([{ check: 'prohibited_apps', matched: ['obs'] }]);
    mode.leave('end of test');
  });

  it('reports everything running when the checks could not read the list of applications', async () => {
    const { mode, signals, running } = harness();
    mode.notePreflight({ matches: null, displays: 1 });
    running.push('anydesk');
    await mode.enter(OPTIONS, BUILD);
    expect(findings(signals)).toMatchObject([{ check: 'remote_access', matched: ['anydesk'] }]);
    mode.leave('end of test');
  });

  it('reports nothing at entry when nothing prohibited is running, and a tool only once', async () => {
    vi.useFakeTimers();
    const { mode, signals, running } = harness();
    mode.notePreflight({ matches: [], displays: 1 });
    await mode.enter(OPTIONS, BUILD);
    expect(findings(signals)).toHaveLength(0);
    running.push('anydesk');
    await vi.advanceTimersByTimeAsync(20_000);
    expect(findings(signals)).toHaveLength(1);
    expect(findings(signals)[0]?.detail).not.toContain('Already running');
    await vi.advanceTimersByTimeAsync(40_000);
    expect(findings(signals)).toHaveLength(1);
    mode.leave('end of test');
  });

  it('reports a display connected after the checks, and not one the checks had reported', async () => {
    const connectedSince = harness();
    connectedSince.mode.notePreflight({ matches: [], displays: 1 });
    os.connected.displays = 2;
    await connectedSince.mode.enter(OPTIONS, BUILD);
    expect(displays(connectedSince.signals)).toEqual([{ type: 'display-changed', displayCount: 2 }]);
    connectedSince.mode.leave('end of test');

    const reportedByChecks = harness();
    reportedByChecks.mode.notePreflight({ matches: [], displays: 2 });
    await reportedByChecks.mode.enter(OPTIONS, BUILD);
    expect(displays(reportedByChecks.signals)).toHaveLength(0);
    reportedByChecks.mode.leave('end of test');

    const noChecks = harness();
    await noChecks.mode.enter(OPTIONS, BUILD);
    expect(displays(noChecks.signals)).toEqual([{ type: 'display-changed', displayCount: 2 }]);
    noChecks.mode.leave('end of test');

    os.connected.displays = 1;
    const permitted = harness();
    await permitted.mode.enter(OPTIONS, BUILD);
    expect(displays(permitted.signals)).toHaveLength(0);
    permitted.mode.leave('end of test');
  });
});
