/**
 * Platform capability adapters.
 *
 * Each operating system implements the same interface. A probe that cannot
 * determine its answer says so (`UNABLE_TO_VERIFY`, `UNSUPPORTED`,
 * `PERMISSION_UNAVAILABLE`); it never reports a pass it has not established.
 */

import type { CapabilityStatus } from '@securec/shared-types';

export interface ProbeResult {
  status: CapabilityStatus;
  detail: string;
  data?: Record<string, unknown>;
}

/** What is in the foreground when the examination window is not. */
export type ForegroundKind =
  /** Another application's window. */
  | 'other_application'
  /** Operating-system shell surfaces: taskbar, notifications, start menu, lock screen, consent prompts. */
  | 'system_ui'
  /** The task switcher itself (Alt+Tab, Mission Control). Evidence of a user-initiated switch. */
  | 'task_switcher'
  /** Assistive technology such as a screen reader, magnifier or on-screen keyboard. */
  | 'accessibility'
  /** A window belonging to this application. */
  | 'self'
  /** No foreground window could be identified. */
  | 'unknown';

export interface ForegroundSample {
  kind: ForegroundKind;
  /** Executable or application name, lower-cased. Never a window title. */
  process: string;
  /** Milliseconds since the focus loss began. */
  atMs: number;
}

export interface ForegroundProbe {
  /** Whether this platform and session can identify the foreground application at all. */
  readonly supported: boolean;
  readonly unsupportedReason: string;
  start(): Promise<void>;
  sample(): Promise<Omit<ForegroundSample, 'atMs'>>;
  stop(): void;
}

export interface RunningMatch {
  id: string;
  label: string;
  category: string;
  /** 'application': a user-facing program is running. 'service': only a background service was seen.
   *  'active_session': a helper that normally exists only while a session or share is in progress. */
  kind: 'application' | 'service' | 'active_session';
}

export interface PlatformAdapter {
  readonly platform: 'windows' | 'macos' | 'linux';
  /** Human-readable session description, for example "Windows 11" or "Linux (Wayland)". */
  describe(): Promise<string>;
  operatingSystem(): Promise<ProbeResult>;
  virtualMachine(): Promise<ProbeResult>;
  remoteSession(): Promise<ProbeResult>;
  /** Names of running processes, lower-cased, without path or extension. Stays on this machine. */
  runningProcessNames(): Promise<string[] | null>;
  createForegroundProbe(): ForegroundProbe;
}
