import { describe, expect, it } from 'vitest';

import type { ForegroundKind, ForegroundSample } from '../../platform/types';
import {
  classifyFocusLoss,
  DEFAULT_DWELL_MS,
  type FocusObservation,
  nextSampleDelay,
} from '../../security/focusClassifier';

const CONFIRM = 1500;

function samples(...entries: [ForegroundKind, number, string?][]): ForegroundSample[] {
  return entries.map(([kind, atMs, process]) => ({ kind, atMs, process: process ?? (kind === 'other_application' ? 'chrome' : '') }));
}

function observe(partial: Partial<FocusObservation>): FocusObservation {
  return {
    samples: [],
    probeSupported: true,
    screenLocked: false,
    suspended: false,
    regainedAfterMs: null,
    elapsedMs: 0,
    hint: 'none',
    confirmMs: CONFIRM,
    dwellMs: DEFAULT_DWELL_MS,
    ...partial,
  };
}

describe('confirmed application switch', () => {
  it('is confirmed when the task switcher was seen and another application is in front', () => {
    const verdict = classifyFocusLoss(
      observe({ samples: samples(['task_switcher', 250], ['other_application', 1500, 'chrome']), elapsedMs: 1500 }),
    );
    expect(verdict).toMatchObject({
      category: 'APPLICATION_SWITCH_CONFIRMED',
      confidence: 'CONFIRMED',
      classification: 'other_application',
      process: 'chrome',
      userInitiated: true,
      final: true,
    });
  });

  it('is confirmed when a switching key was pressed just before', () => {
    const verdict = classifyFocusLoss(
      observe({ samples: samples(['other_application', 250], ['other_application', 1500]), elapsedMs: 1500, hint: 'task_switcher_key' }),
    );
    expect(verdict.category).toBe('APPLICATION_SWITCH_CONFIRMED');
    expect(verdict.userInitiated).toBe(true);
  });

  it('without any sign the student chose to switch, waits for the full dwell period', () => {
    const early = classifyFocusLoss(
      observe({ samples: samples(['other_application', 250], ['other_application', 1500]), elapsedMs: 1500 }),
    );
    // An uninvited pop-up looks exactly like this. Not reportable yet.
    expect(early).toMatchObject({ category: null, final: false });

    const later = classifyFocusLoss(
      observe({
        samples: samples(['other_application', 250], ['other_application', 1500], ['other_application', 3500], ['other_application', 5300]),
        elapsedMs: 5300,
      }),
    );
    expect(later).toMatchObject({ category: 'APPLICATION_SWITCH_CONFIRMED', confidence: 'CONFIRMED', userInitiated: false });
  });

  it('measures dwell from when the other application actually came to the front', () => {
    // A system dialog for 4 s, then another application for only 1.2 s.
    const verdict = classifyFocusLoss(
      observe({
        samples: samples(['system_ui', 250], ['system_ui', 1500], ['system_ui', 3500], ['other_application', 4500], ['other_application', 5700]),
        elapsedMs: 5700,
      }),
    );
    expect(verdict.category).toBeNull();
    expect(verdict.final).toBe(false);
  });

  it('a mere system key press (Alt or Windows) is not treated as choosing to switch', () => {
    const verdict = classifyFocusLoss(
      observe({ samples: samples(['other_application', 250], ['other_application', 1500]), elapsedMs: 1500, hint: 'system_key' }),
    );
    expect(verdict.category).toBeNull();
  });
});

describe('everything that is not a confirmed switch', () => {
  it('never reports CONFIRMED confidence for an application that was only briefly in front', () => {
    for (const hint of ['none', 'task_switcher_key'] as const) {
      const verdict = classifyFocusLoss(
        observe({ samples: samples(['other_application', 250, 'teams']), regainedAfterMs: 900, elapsedMs: 900, hint }),
      );
      expect(verdict.category).toBe('EXAM_FOCUS_LOST');
      expect(verdict.classification).toBe('other_application_brief');
      expect(verdict.confidence).not.toBe('CONFIRMED');
      expect(verdict.final).toBe(true);
    }
  });

  it('classifies system surfaces, assistive tools and transient losses as low confidence', () => {
    const cases: [ForegroundKind, string][] = [
      ['system_ui', 'system_dialog'],
      ['task_switcher', 'system_dialog'],
      ['accessibility', 'accessibility_tool'],
    ];
    for (const [kind, classification] of cases) {
      const verdict = classifyFocusLoss(observe({ samples: samples([kind, 250]), regainedAfterMs: 700, elapsedMs: 700 }));
      expect(verdict).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification });
    }
    const transient = classifyFocusLoss(observe({ samples: [], regainedAfterMs: 120, elapsedMs: 120 }));
    expect(transient).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'transient' });
  });

  it('reports a notification or consent prompt that stays in front as a system dialog, not a switch', () => {
    const verdict = classifyFocusLoss(
      observe({ samples: samples(['system_ui', 250], ['system_ui', 1500], ['system_ui', 5200]), elapsedMs: 5200 }),
    );
    expect(verdict).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'system_dialog', final: true });
  });

  it('an assistive tool in front is never a violation, however long it stays', () => {
    const verdict = classifyFocusLoss(
      observe({ samples: samples(['accessibility', 250], ['accessibility', 1500], ['accessibility', 9000]), elapsedMs: 9000 }),
    );
    expect(verdict).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'accessibility_tool' });
  });

  it("ignores focus moving to one of the application's own windows", () => {
    const verdict = classifyFocusLoss(observe({ samples: samples(['self', 250], ['self', 1500]), elapsedMs: 1500 }));
    expect(verdict).toMatchObject({ category: null, final: true });
  });
});

describe('screen lock and sleep', () => {
  it('take precedence over anything sampled and are separate categories', () => {
    const lock = classifyFocusLoss(
      observe({ screenLocked: true, samples: samples(['other_application', 250], ['other_application', 6000]), elapsedMs: 6000 }),
    );
    expect(lock).toMatchObject({ category: 'SCREEN_LOCKED', confidence: 'CONFIRMED', classification: 'screen_lock' });
    const sleep = classifyFocusLoss(observe({ suspended: true, elapsedMs: 100 }));
    expect(sleep).toMatchObject({ category: 'SYSTEM_SLEEP', confidence: 'CONFIRMED', classification: 'system_sleep' });
  });
});

describe('platforms that cannot identify the foreground application (Wayland)', () => {
  it('report an unknown loss at medium confidence, never a confirmed switch', () => {
    const waiting = classifyFocusLoss(observe({ probeSupported: false, elapsedMs: 800 }));
    expect(waiting.category).toBeNull();
    for (const elapsed of [1500, 6000, 60000]) {
      const verdict = classifyFocusLoss(observe({ probeSupported: false, elapsedMs: elapsed, hint: 'task_switcher_key' }));
      expect(verdict).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'MEDIUM', classification: 'unknown', final: true });
    }
    const back = classifyFocusLoss(observe({ probeSupported: false, regainedAfterMs: 400, elapsedMs: 400 }));
    expect(back).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'LOW', classification: 'unknown' });
  });

  it('an unidentifiable foreground window on a supported platform is also only medium confidence', () => {
    const verdict = classifyFocusLoss(
      observe({ samples: samples(['unknown', 250], ['unknown', 1500], ['unknown', 5500]), elapsedMs: 5500 }),
    );
    expect(verdict).toMatchObject({ category: 'EXAM_FOCUS_LOST', confidence: 'MEDIUM', classification: 'unknown' });
  });
});

describe('exhaustive safety property', () => {
  it('CONFIRMED application switch always has another application in front and focus still away', () => {
    const kinds: ForegroundKind[] = ['other_application', 'system_ui', 'task_switcher', 'accessibility', 'self', 'unknown'];
    let confirmed = 0;
    for (const first of kinds) {
      for (const second of kinds) {
        for (const third of kinds) {
          for (const regained of [null, 300, 2000, 7000]) {
            for (const hint of ['none', 'system_key', 'task_switcher_key'] as const) {
              for (const supported of [true, false]) {
                const taken = samples([first, 250], [second, 1500], [third, 6000]);
                const verdict = classifyFocusLoss(
                  observe({ samples: supported ? taken : [], probeSupported: supported, regainedAfterMs: regained, elapsedMs: regained ?? 6000, hint }),
                );
                if (verdict.category === 'APPLICATION_SWITCH_CONFIRMED') {
                  confirmed += 1;
                  expect(verdict.confidence).toBe('CONFIRMED');
                  expect(regained).toBeNull();
                  expect(supported).toBe(true);
                  expect(third).toBe('other_application');
                } else {
                  expect(verdict.confidence).not.toBe('CONFIRMED');
                }
              }
            }
          }
        }
      }
    }
    expect(confirmed).toBeGreaterThan(0);
  });
});

describe('nextSampleDelay', () => {
  it('samples early, at the confirmation time, then once a second', () => {
    expect(nextSampleDelay(0, 1500)).toBe(250);
    expect(nextSampleDelay(250, 1500)).toBe(1250);
    expect(nextSampleDelay(1500, 1500)).toBe(1000);
    expect(nextSampleDelay(9000, 1500)).toBe(1000);
  });
});
