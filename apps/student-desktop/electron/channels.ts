/**
 * The complete IPC surface between the renderer and the main process.
 *
 * The renderer is sandboxed and has no Node or Electron access. Everything it
 * may ask of the main process is listed here, and nothing here takes a file
 * path, a command or a URL other than the examination server's address.
 */

import type { CapabilityStatus, ClientEventCategory, Confidence, Platform, PreflightReportItem } from '@securec/shared-types';

export const CHANNELS = {
  appInfo: 'app:info',
  setServerUrl: 'server:set',
  runPreflight: 'preflight:run',
  enterExamMode: 'exam:enter',
  leaveExamMode: 'exam:leave',
  recoverySave: 'recovery:save',
  recoveryLoad: 'recovery:load',
  recoveryMarkAcknowledged: 'recovery:ack',
  recoveryClear: 'recovery:clear',
  eventQueueSave: 'events:save',
  eventQueueLoad: 'events:load',
  startOidc: 'oidc:start',
  setFontZoom: 'ui:zoom',
  quit: 'app:quit',
  signal: 'security:signal',
} as const;

export interface AppInfo {
  version: string;
  platform: Platform | 'unsupported';
  osVersion: string;
  isPackaged: boolean;
  /** Identifies this installation; stable across launches. */
  instanceId: string;
  /** Identifies this launch. */
  launchId: string;
  /** The configured examination server origin, or '' if none yet. */
  serverOrigin: string;
  /** True when the address was provisioned by the institution and cannot be changed here. */
  serverLocked: boolean;
  /** Set when the previous window process ended abnormally. */
  recoveredFromCrash: boolean;
}

export interface ServerCheckResult {
  ok: boolean;
  origin: string;
  institution: string;
  minClientVersion: string;
  reason: string;
}

export interface ExamModeResult {
  /** The observers are installed and examination mode is in force. */
  ok: boolean;
  /** The window was confirmed to be in full-screen kiosk mode after asking for it. */
  kiosk: boolean;
  /** Automated-test run: the real window was deliberately left alone. */
  simulated: boolean;
  contentProtection: CapabilityStatus;
  foregroundDetection: CapabilityStatus;
  detail: string;
}

/** Messages the main process sends to the renderer while in examination mode. */
export type SecuritySignal =
  | { type: 'focus-lost'; lossId: number }
  | {
      type: 'focus-verdict';
      lossId: number;
      category: ClientEventCategory;
      confidence: Confidence;
      classification: string;
      process: string;
      userInitiated: boolean;
      durationMs: number;
      probeStatus: CapabilityStatus;
    }
  | { type: 'focus-restored'; lossId: number; durationMs: number }
  | { type: 'display-changed'; displayCount: number }
  | { type: 'runtime-finding'; check: 'remote_access' | 'prohibited_apps'; status: CapabilityStatus; detail: string; matched: string[] }
  | { type: 'power'; event: 'lock' | 'unlock' | 'suspend' | 'resume' }
  | { type: 'close-requested' }
  | { type: 'exam-mode-released'; reason: string };

export interface RecoveryRecordDto {
  sessionId: string;
  questionId: string;
  revisionNo: number;
  source: string;
  sha256: string;
  createdAt: string;
  acknowledged: boolean;
  acknowledgedRevisionNo?: number;
}

/** What `window.securec` exposes to the renderer. */
export interface SecureCBridge {
  getAppInfo(): Promise<AppInfo>;
  setServerUrl(payload: { url: string }): Promise<ServerCheckResult>;
  runPreflight(payload: { prohibitedCategories: string[]; maxDisplays: number }): Promise<PreflightReportItem[]>;
  enterExamMode(payload: {
    sessionId: string;
    contentProtection: boolean;
    focusConfirmMs: number;
    recordForegroundProcess: boolean;
    prohibitedCategories: string[];
    maxDisplays: number;
  }): Promise<ExamModeResult>;
  leaveExamMode(): Promise<void>;
  recoverySave(payload: RecoveryRecordDto): Promise<void>;
  recoveryLoad(payload: { sessionId: string }): Promise<RecoveryRecordDto[]>;
  recoveryMarkAcknowledged(payload: { sessionId: string; questionId: string; revisionNo: number }): Promise<void>;
  recoveryClear(payload: { sessionId: string }): Promise<void>;
  eventQueueSave(payload: { sessionId: string; events: unknown[] }): Promise<void>;
  eventQueueLoad(payload: { sessionId: string }): Promise<unknown[]>;
  startOidc(): Promise<{ code: string; codeVerifier: string }>;
  setFontZoom(payload: { factor: number }): Promise<void>;
  quit(): Promise<void>;
  onSecuritySignal(listener: (signal: SecuritySignal) => void): () => void;
}
