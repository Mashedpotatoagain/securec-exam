/**
 * Client-side preflight: the checks only the laptop can perform.
 *
 * Each check answers with one of the six capability statuses. The server adds
 * its own checks and decides whether the student may enter; this module only
 * reports. A check that throws or times out is reported as UNABLE_TO_VERIFY.
 */

import type { ClientCheckKey, PreflightReportItem } from '@securec/shared-types';

import { matchProhibited, REMOTE_CATEGORIES, SHARING_CATEGORIES, summariseMatches } from '../platform/processes';
import type { PlatformAdapter, ProbeResult } from '../platform/types';
import type { RecoveryStore } from '../recovery/store';

export const MIN_FREE_BYTES = 200 * 1024 * 1024;

export interface PreflightEnvironment {
  adapter: PlatformAdapter | null;
  store: RecoveryStore;
  displayCount: () => number;
  /** Whether a real window can be put into examination mode on this platform. */
  canEnterKiosk: () => boolean;
  /** Whether the window can be excluded from screen capture here. */
  contentProtection: () => ProbeResult;
  accessibility: () => ProbeResult;
  /**
   * Told what these checks saw, so that examination mode can report what appears between the
   * checks and the start instead of taking it for something the checks had dealt with.
   */
  noteSeen?: (seen: PreflightSeen) => void;
}

/** What one run of the checks saw. `matches` is null when the list of running applications could not be read. */
export interface PreflightSeen {
  matches: string[] | null;
  displays: number;
}

type Report = Omit<PreflightReportItem, 'key'>;

async function guarded(probe: () => Promise<ProbeResult> | ProbeResult): Promise<Report> {
  try {
    const result = await probe();
    return { status: result.status, detail: result.detail.slice(0, 480), data: result.data ?? {} };
  } catch {
    return { status: 'UNABLE_TO_VERIFY', detail: 'This check could not be completed.', data: {} };
  }
}

/** Combine the session probe and the process check into one remote-access result. */
export function combineRemote(session: ProbeResult, processes: ProbeResult | null): ProbeResult {
  if (session.status === 'CONFIRMED_CONDITION' || session.status === 'POTENTIAL_VIOLATION') return session;
  if (processes && processes.status === 'POTENTIAL_VIOLATION') return processes;
  const unverified = [session, processes].filter((r): r is ProbeResult => r !== null && r.status !== 'SUPPORTED_ACTIVE');
  if (processes === null) {
    return { status: 'UNABLE_TO_VERIFY', detail: `${session.detail} The list of running applications could not be read.` };
  }
  if (unverified.length > 0) {
    return {
      status: 'UNABLE_TO_VERIFY',
      detail: unverified.map((r) => r.detail).join(' '),
      data: processes.data,
    };
  }
  return { status: 'SUPPORTED_ACTIVE', detail: `${session.detail} ${processes.detail}`.trim(), data: processes.data };
}

export async function runClientPreflight(
  environment: PreflightEnvironment,
  options: { prohibitedCategories: string[]; maxDisplays: number },
): Promise<PreflightReportItem[]> {
  const { adapter, store } = environment;
  const unsupported: ProbeResult = { status: 'UNSUPPORTED', detail: 'This operating system is not supported.' };

  // Read the process list once; it is used locally and then dropped.
  const processNames = adapter ? await adapter.runningProcessNames().catch(() => null) : null;
  const categories = new Set(options.prohibitedCategories);
  const remoteCategories = REMOTE_CATEGORIES.filter((c) => categories.has(c));
  const sharingCategories = SHARING_CATEGORIES.filter((c) => categories.has(c));
  const health = await store.health().catch(() => ({ writable: false, encrypted: false, freeBytes: null }));

  const checks: Record<Exclude<ClientCheckKey, 'server_connectivity' | 'clock_sync' | 'paste_guard'>, () => Promise<ProbeResult> | ProbeResult> = {
    operating_system: () => (adapter ? adapter.operatingSystem() : unsupported),
    kiosk_mode: () =>
      environment.canEnterKiosk()
        ? {
            status: 'SUPPORTED_ACTIVE',
            detail:
              'A display is available for the full-screen examination window. Full-screen mode is applied and confirmed when ' +
              'the examination starts. Operating-system shortcuts remain available; leaving the window is detected, not prevented.',
          }
        : { status: 'UNABLE_TO_VERIFY', detail: 'No display is available for a full-screen window.' },
    // Not a probe: the window framework reports focus changes on every supported platform.
    focus_monitoring: () => ({
      status: 'SUPPORTED_ACTIVE',
      detail: 'This application is told when its window loses focus. Which application took focus is a separate check.',
    }),
    foreground_detection: async () => {
      if (!adapter) return unsupported;
      const probe = adapter.createForegroundProbe();
      if (!probe.supported) return { status: 'UNSUPPORTED', detail: probe.unsupportedReason };
      try {
        await probe.start();
        if (!probe.supported) return { status: 'UNABLE_TO_VERIFY', detail: probe.unsupportedReason };
        const sample = await probe.sample();
        if (sample.kind === 'unknown') {
          return {
            status: 'UNABLE_TO_VERIFY',
            detail: 'The focused application could not be identified. Focus changes will be reviewed by an invigilator.',
          };
        }
        return { status: 'SUPPORTED_ACTIVE', detail: 'The application that takes focus can be identified.' };
      } finally {
        probe.stop();
      }
    },
    content_protection: () => environment.contentProtection(),
    virtual_machine: () => (adapter ? adapter.virtualMachine() : unsupported),
    remote_access: async () => {
      if (!adapter) return unsupported;
      const session = await adapter.remoteSession();
      const processes =
        remoteCategories.length === 0
          ? { status: 'SUPPORTED_ACTIVE' as const, detail: '' }
          : processNames === null
            ? null
            : summariseMatches(matchProhibited(processNames, remoteCategories), 'remote-access');
      return combineRemote(session, processes);
    },
    prohibited_apps: () => {
      if (!adapter) return unsupported;
      if (sharingCategories.length === 0) {
        return { status: 'SUPPORTED_ACTIVE', detail: 'This examination does not restrict screen-sharing applications.' };
      }
      if (processNames === null) {
        return { status: 'UNABLE_TO_VERIFY', detail: 'The list of running applications could not be read.' };
      }
      return summariseMatches(matchProhibited(processNames, sharingCategories), 'screen-sharing or screen-capture');
    },
    display_configuration: () => {
      const count = environment.displayCount();
      if (count < 1) return { status: 'UNABLE_TO_VERIFY', detail: 'The number of displays could not be read.' };
      return {
        status: count > options.maxDisplays ? 'POTENTIAL_VIOLATION' : 'SUPPORTED_ACTIVE',
        detail: `${count} display${count === 1 ? '' : 's'} connected; ${options.maxDisplays} permitted.`,
        data: { display_count: count },
      };
    },
    recovery_storage: () =>
      health.writable
        ? {
            status: 'SUPPORTED_ACTIVE',
            detail: health.encrypted
              ? 'Local recovery copies are written and encrypted with the operating system.'
              : 'Local recovery copies are written. Operating-system encryption is not available here, so they are stored unencrypted.',
            data: { encrypted: health.encrypted },
          }
        : { status: 'CONFIRMED_CONDITION', detail: 'The local recovery folder cannot be written.' },
    disk_space: () => {
      if (health.freeBytes === null) return { status: 'UNABLE_TO_VERIFY', detail: 'Free disk space could not be read.' };
      const megabytes = Math.floor(health.freeBytes / (1024 * 1024));
      return {
        status: health.freeBytes >= MIN_FREE_BYTES ? 'SUPPORTED_ACTIVE' : 'POTENTIAL_VIOLATION',
        detail: `${megabytes} MB free.`,
        data: { free_mb: megabytes },
      };
    },
    accessibility: () => environment.accessibility(),
  };

  environment.noteSeen?.({
    matches:
      processNames === null
        ? null
        : matchProhibited(processNames, [...remoteCategories, ...sharingCategories]).map((m) => `${m.id}:${m.kind}`),
    displays: environment.displayCount(),
  });

  const items: PreflightReportItem[] = [];
  for (const [key, probe] of Object.entries(checks) as [ClientCheckKey, () => Promise<ProbeResult> | ProbeResult][]) {
    items.push({ key, ...(await guarded(probe)) });
  }
  return items;
}
