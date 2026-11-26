/**
 * Why the editor is locked, if it is.
 *
 * Input is suspended (never discarded) whenever the examination cannot or must
 * not continue for the moment. One reason is shown at a time, the most
 * important first.
 */

import type { ExamStatus, SessionState } from '@securec/shared-types';

export type LockReason =
  | 'submitting'
  | 'suspended'
  | 'recovery'
  | 'time-up'
  | 'paused'
  | 'focus'
  | 'offline'
  | 'elsewhere';

export interface LockInputs {
  sessionState: SessionState;
  examStatus: ExamStatus;
  submitting: boolean;
  timeUp: boolean;
  /** The examination window does not have focus, or a focus loss is still being assessed by the server. */
  focusAway: boolean;
  connection: 'online' | 'reconnecting' | 'offline';
  connectivityMode: 'STRICT' | 'LIMITED_OFFLINE';
  /** Seconds the client has been offline. */
  offlineSeconds: number;
  offlineGraceSeconds: number;
  /** The server reports this session bound to another application instance. */
  activeElsewhere: boolean;
}

export function deriveLock(inputs: LockInputs): LockReason | null {
  if (inputs.activeElsewhere) return 'elsewhere';
  if (inputs.submitting) return 'submitting';
  if (inputs.sessionState === 'EXAM_SUSPENDED') return 'suspended';
  if (inputs.sessionState === 'RECOVERY_PENDING') return 'recovery';
  if (inputs.timeUp) return 'time-up';
  if (inputs.examStatus === 'PAUSED') return 'paused';
  if (inputs.focusAway) return 'focus';
  if (inputs.connection === 'offline') {
    // Strict connectivity: no editing while disconnected.
    if (inputs.connectivityMode === 'STRICT') return 'offline';
    // Limited offline editing: allowed for the configured grace period only.
    if (inputs.offlineSeconds >= inputs.offlineGraceSeconds) return 'offline';
  }
  return null;
}

export const LOCK_TEXT: Record<LockReason, { title: string; body: string }> = {
  submitting: { title: 'Submitting your examination', body: 'Please wait. Do not close the application.' },
  suspended: {
    title: 'Your session is suspended',
    body: 'An invigilator has been notified and will review it. Your work is saved. Raise your hand if you need help.',
  },
  recovery: {
    title: 'Waiting for an invigilator',
    body: 'Your session needs an invigilator to authorise it before you can continue. Your saved work is safe.',
  },
  'time-up': { title: 'Time is up', body: 'Your work is being submitted.' },
  paused: { title: 'The examination is paused', body: 'The clock is stopped. Wait for the invigilator to resume.' },
  focus: {
    title: 'The examination window lost focus',
    body: 'Typing is suspended while the examination window is not in front. Click here to continue.',
  },
  offline: {
    title: 'Connection lost',
    body: 'Reconnecting to the examination server. Your work is saved on this computer and will be sent when the connection returns.',
  },
  elsewhere: {
    title: 'This examination is open elsewhere',
    body: 'Your session is active in another window or on another device. Ask an invigilator for help.',
  },
};
