/**
 * Classifying a loss of focus.
 *
 * Losing focus is not cheating. A notification, a consent prompt, the lock
 * screen, an assistive tool or another program popping up uninvited all take
 * focus away. This module turns what was observed into a category and a
 * confidence, and it is deliberately conservative about the one outcome that
 * can end an examination.
 *
 * `APPLICATION_SWITCH_CONFIRMED` with confidence `CONFIRMED` is reported only
 * when another application is in the foreground, the examination window has
 * not regained focus, AND either
 *   (a) the student visibly initiated the switch (the task switcher was seen,
 *       or a switching key was pressed in the examination window just before), or
 *   (b) the other application stayed in the foreground for the full dwell
 *       period, long enough that an uninvited pop-up would have been dismissed.
 * Everything else is `EXAM_FOCUS_LOST` with a lower confidence, which the
 * server never turns into automatic finalisation.
 *
 * Pure functions only: no timers, no Electron. The caller collects samples.
 */

import type { ClientEventCategory, Confidence } from '@securec/shared-types';

import type { ForegroundKind, ForegroundSample } from '../platform/types';

export type SwitchHint = 'task_switcher_key' | 'system_key' | 'none';

export interface FocusObservation {
  /** Foreground samples taken while focus was away, oldest first. */
  samples: readonly ForegroundSample[];
  /** Whether the platform can identify the foreground application at all. */
  probeSupported: boolean;
  /** The screen was locked around the time focus was lost. */
  screenLocked: boolean;
  /** The system went to sleep around the time focus was lost. */
  suspended: boolean;
  /** Milliseconds until focus returned, or null if it has not. */
  regainedAfterMs: number | null;
  /** Milliseconds elapsed since focus was lost, when this decision is being made. */
  elapsedMs: number;
  /** A switching key seen in the examination window shortly before the loss. */
  hint: SwitchHint;
  /** Time after which a foreground application is considered established. */
  confirmMs: number;
  /** Time another application must stay in front when there is no sign the student chose to switch. */
  dwellMs: number;
}

export type FocusClassification =
  | 'screen_lock'
  | 'system_sleep'
  | 'other_application'
  | 'other_application_brief'
  | 'system_dialog'
  | 'accessibility_tool'
  | 'transient'
  | 'unknown';

export interface FocusVerdict {
  /** null means: not enough information yet; sample again. */
  category: ClientEventCategory | null;
  confidence: Confidence;
  classification: FocusClassification;
  /** Process name of the other application, when one was identified. */
  process: string;
  userInitiated: boolean;
  /** True when no later sample can change the verdict. */
  final: boolean;
}

function pending(): FocusVerdict {
  return { category: null, confidence: 'LOW', classification: 'unknown', process: '', userInitiated: false, final: false };
}

function lastOf(samples: readonly ForegroundSample[], kinds: readonly ForegroundKind[]): ForegroundSample | undefined {
  for (let i = samples.length - 1; i >= 0; i -= 1) {
    const sample = samples[i];
    if (sample && kinds.includes(sample.kind)) return sample;
  }
  return undefined;
}

export function classifyFocusLoss(observation: FocusObservation): FocusVerdict {
  const { samples, regainedAfterMs, elapsedMs, confirmMs, dwellMs } = observation;
  const regained = regainedAfterMs !== null;

  if (observation.screenLocked) {
    return { category: 'SCREEN_LOCKED', confidence: 'CONFIRMED', classification: 'screen_lock', process: '', userInitiated: false, final: true };
  }
  if (observation.suspended) {
    return { category: 'SYSTEM_SLEEP', confidence: 'CONFIRMED', classification: 'system_sleep', process: '', userInitiated: false, final: true };
  }

  const sawSwitcher = samples.some((s) => s.kind === 'task_switcher');
  const userInitiated = sawSwitcher || observation.hint === 'task_switcher_key';
  const other = lastOf(samples, ['other_application']);
  const latest = samples[samples.length - 1];

  // Focus came back before anything was established.
  if (regained) {
    if (other) {
      // Another application was in front, but only briefly. Report it for review; do not call it confirmed.
      return {
        category: 'EXAM_FOCUS_LOST',
        confidence: userInitiated ? 'HIGH' : 'MEDIUM',
        classification: 'other_application_brief',
        process: other.process,
        userInitiated,
        final: true,
      };
    }
    const accessibility = lastOf(samples, ['accessibility']);
    if (accessibility) {
      return { category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'accessibility_tool', process: '', userInitiated: false, final: true };
    }
    if (lastOf(samples, ['system_ui', 'task_switcher'])) {
      return { category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'system_dialog', process: '', userInitiated, final: true };
    }
    return {
      category: 'EXAM_FOCUS_LOST',
      confidence: 'LOW',
      classification: observation.probeSupported ? 'transient' : 'unknown',
      process: '',
      userInitiated: false,
      final: true,
    };
  }

  // Focus is still away.
  if (!observation.probeSupported) {
    if (elapsedMs < confirmMs) return pending();
    // The platform cannot say what took focus. Medium confidence: enough to ask a human, never to finalise.
    return { category: 'EXAM_FOCUS_LOST', confidence: 'MEDIUM', classification: 'unknown', process: '', userInitiated: false, final: true };
  }
  if (elapsedMs < confirmMs || !latest) return pending();

  if (latest.kind === 'other_application') {
    const establishedSince = firstContinuousSince(samples, 'other_application');
    const dwell = elapsedMs - establishedSince;
    if (userInitiated || dwell >= dwellMs) {
      return {
        category: 'APPLICATION_SWITCH_CONFIRMED',
        confidence: 'CONFIRMED',
        classification: 'other_application',
        process: latest.process,
        userInitiated,
        final: true,
      };
    }
    // Possibly an uninvited pop-up. Keep watching until the dwell period has passed.
    return {
      category: null,
      confidence: 'HIGH',
      classification: 'other_application',
      process: latest.process,
      userInitiated: false,
      final: false,
    };
  }
  if (latest.kind === 'accessibility') {
    return { category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'accessibility_tool', process: '', userInitiated: false, final: elapsedMs >= dwellMs };
  }
  if (latest.kind === 'system_ui' || latest.kind === 'task_switcher') {
    // A system surface is in front. It may be followed by an application; keep sampling for a while.
    return { category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'system_dialog', process: '', userInitiated, final: elapsedMs >= dwellMs };
  }
  if (latest.kind === 'self') {
    // One of this application's own windows has focus (a dialog). Not a loss worth reporting.
    return { category: null, confidence: 'LOW', classification: 'transient', process: '', userInitiated: false, final: true };
  }
  return { category: 'EXAM_FOCUS_LOST', confidence: 'MEDIUM', classification: 'unknown', process: '', userInitiated: false, final: elapsedMs >= dwellMs };
}

/** Time of the first sample in the unbroken run of `kind` that ends at the latest sample. */
function firstContinuousSince(samples: readonly ForegroundSample[], kind: ForegroundKind): number {
  let since = samples[samples.length - 1]?.atMs ?? 0;
  for (let i = samples.length - 1; i >= 0; i -= 1) {
    const sample = samples[i];
    if (!sample || sample.kind !== kind) break;
    since = sample.atMs;
  }
  return since;
}

/**
 * How long to wait before the next foreground sample: one early look, one at the
 * confirmation time, then once a second until the verdict is final.
 */
export function nextSampleDelay(elapsedMs: number, confirmMs: number): number {
  if (elapsedMs < 250) return 250 - elapsedMs;
  if (elapsedMs < confirmMs) return confirmMs - elapsedMs;
  return 1000;
}

export const DEFAULT_DWELL_MS = 5000;
/** Stop watching an unresolved loss after this long and report what is known. */
export const MAX_WATCH_MS = 60_000;
/** A switching key counts as a hint only if pressed this recently before the loss. */
export const HINT_WINDOW_MS = 1500;
