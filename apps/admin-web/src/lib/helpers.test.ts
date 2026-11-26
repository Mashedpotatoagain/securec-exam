import { webcrypto } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import { backoffDelay } from './backoff';
import { fileNameFromDisposition } from './download';
import {
  countEntries,
  formatBytes,
  formatDateTime,
  formatDuration,
  formatPercent,
  formatRelative,
  formatTime,
  fromDateTimeLocal,
  humanise,
  parseInteger,
  plural,
  stringifyDetails,
  toDateTimeLocal,
} from './format';
import {
  ADVISORY_ONLY_CATEGORIES,
  describeConfidence,
  describeSessionState,
  describeSeverity,
  ENFORCEMENT_OPTIONS,
  enforcementOptionsFor,
  isAdvisoryCategory,
} from './labels';
import { describeRange, describeRanges, highlightedLines, regionPairs, regionsFor, splitLines } from './lines';
import { base64UrlEncode, challengeFor, createState, createVerifier, sameString } from './pkce';
import { problemsFromDetails } from './problems';

const crypto = webcrypto as unknown as Crypto;

describe('PKCE', () => {
  it('derives the S256 challenge of RFC 7636, appendix B', async () => {
    const verifier = 'dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk';
    await expect(challengeFor(verifier, crypto)).resolves.toBe('E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM');
  });

  it('creates verifiers the server accepts: 43 to 128 unreserved characters', async () => {
    const verifier = createVerifier(48, crypto);
    expect(verifier).toMatch(/^[A-Za-z0-9_-]{43,128}$/);
    expect(verifier).toHaveLength(64);
    expect(await challengeFor(verifier, crypto)).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(createVerifier(32, crypto)).toHaveLength(43);
    expect(createVerifier(96, crypto)).toHaveLength(128);
  });

  it('refuses lengths outside the range the specification allows', () => {
    expect(() => createVerifier(16, crypto)).toThrow(RangeError);
    expect(() => createVerifier(200, crypto)).toThrow(RangeError);
  });

  it('creates a different verifier and state every time', () => {
    expect(createVerifier(48, crypto)).not.toBe(createVerifier(48, crypto));
    expect(createState(crypto)).not.toBe(createState(crypto));
    expect(createState(crypto)).toMatch(/^[A-Za-z0-9_-]{32}$/);
  });

  it('encodes without padding or URL-unsafe characters', () => {
    expect(base64UrlEncode(new Uint8Array([251, 255, 254]))).toBe('-__-');
    expect(base64UrlEncode(new Uint8Array([1]))).toBe('AQ');
  });

  it('compares state values', () => {
    expect(sameString('abc', 'abc')).toBe(true);
    expect(sameString('abc', 'abd')).toBe(false);
    expect(sameString('abc', 'abcd')).toBe(false);
  });
});

describe('formatting', () => {
  const options = { locale: 'en-GB', timeZone: 'UTC' };

  it('formats instants and shows a dash for missing ones', () => {
    expect(formatDateTime('2026-03-01T09:05:00Z', options)).toBe('1 Mar 2026, 09:05');
    expect(formatTime('2026-03-01T09:05:07Z', options)).toBe('09:05:07');
    expect(formatDateTime(null)).toBe('—');
    expect(formatDateTime('not a date')).toBe('—');
  });

  it('formats relative times', () => {
    const now = Date.parse('2026-03-01T10:00:00Z');
    expect(formatRelative('2026-03-01T09:59:58Z', now)).toBe('just now');
    expect(formatRelative('2026-03-01T09:59:18Z', now)).toBe('42 s ago');
    expect(formatRelative('2026-03-01T09:55:00Z', now)).toBe('5 min ago');
    expect(formatRelative('2026-03-01T07:00:00Z', now)).toBe('3 h ago');
    expect(formatRelative('2026-02-27T10:00:00Z', now)).toBe('2 d ago');
    expect(formatRelative('2026-03-01T10:00:30Z', now)).toBe('just now');
    expect(formatRelative(undefined, now)).toBe('—');
  });

  it('formats durations, sizes and fractions', () => {
    expect(formatDuration(45)).toBe('45 s');
    expect(formatDuration(720)).toBe('12 min');
    expect(formatDuration(3900)).toBe('1 h 05 min');
    expect(formatDuration(null)).toBe('—');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB');
    expect(formatPercent(0.874)).toBe('87%');
    expect(formatPercent(undefined)).toBe('—');
  });

  it('humanises machine identifiers', () => {
    expect(humanise('EXAM_FOCUS_LOST')).toBe('Exam focus lost');
    expect(humanise('session.code_viewed')).toBe('Session code viewed');
    expect(humanise('')).toBe('—');
  });

  it('round-trips a local date and time through the form field format', () => {
    const iso = fromDateTimeLocal('2026-03-01T09:05');
    expect(iso).not.toBeNull();
    expect(toDateTimeLocal(iso)).toBe('2026-03-01T09:05');
    expect(fromDateTimeLocal('')).toBeNull();
    expect(toDateTimeLocal(null)).toBe('');
  });

  it('parses whole numbers strictly', () => {
    expect(parseInteger(' 120 ')).toBe(120);
    expect(parseInteger('-3')).toBe(-3);
    expect(parseInteger('12.5')).toBeNull();
    expect(parseInteger('12abc')).toBeNull();
    expect(parseInteger('')).toBeNull();
  });

  it('pluralises and stringifies', () => {
    expect(plural(1, 'student')).toBe('1 student');
    expect(plural(3, 'student')).toBe('3 students');
    expect(stringifyDetails({ seconds: 12 })).toBe('{"seconds":12}');
    expect(stringifyDetails('text')).toBe('text');
    expect(stringifyDetails(null)).toBe('');
  });

  it('lists only what a count table actually removed, under readable names', () => {
    expect(countEntries({ security_events: 12, heartbeats: 0, incident_reviews: 1 })).toEqual([
      ['Security events', 12],
      ['Incident reviews', 1],
    ]);
    // A count the server did not send as a positive number is not reported as removed.
    expect(countEntries({ submissions: '3', code_revisions: null, transitions: -1, jobs: Number.NaN })).toEqual([]);
    expect(countEntries(undefined)).toEqual([]);
    expect(countEntries({})).toEqual([]);
  });
});

describe('labels', () => {
  it('describes known values and falls back to readable text for unknown ones', () => {
    expect(describeSessionState('EXAM_SUSPENDED')).toEqual({ label: 'Suspended', tone: 'danger' });
    expect(describeSessionState('SOME_NEW_STATE')).toEqual({ label: 'Some new state', tone: 'neutral' });
    expect(describeSessionState(null).label).toBe('Unknown');
  });

  it('never gives confidence an alarm colour: it is certainty, not seriousness', () => {
    for (const value of ['LOW', 'MEDIUM', 'HIGH', 'CONFIRMED']) {
      expect(['neutral', 'info']).toContain(describeConfidence(value).tone);
    }
    expect(describeSeverity('HIGH').tone).toBe('danger');
  });

  it('offers only "record only" for advisory categories, as the server accepts nothing else', () => {
    expect(isAdvisoryCategory('UNUSUAL_CODE_INSERTION')).toBe(true);
    expect(enforcementOptionsFor('UNUSUAL_CODE_INSERTION')).toEqual(['MONITOR_ONLY']);
    for (const category of ADVISORY_ONLY_CATEGORIES) expect(enforcementOptionsFor(category)).toEqual(['MONITOR_ONLY']);
    // Enforceable categories keep every action, including automatic finalising.
    for (const category of ['EXAM_FOCUS_LOST', 'APPLICATION_SWITCH_CONFIRMED', 'EXTERNAL_PASTE_BLOCKED', 'REMOTE_ACCESS_INDICATOR', 'SYSTEM_SLEEP']) {
      expect(isAdvisoryCategory(category)).toBe(false);
      expect(enforcementOptionsFor(category)).toEqual(ENFORCEMENT_OPTIONS);
    }
    expect(ENFORCEMENT_OPTIONS).toContain('AUTO_FINALIZE');
  });
});

describe('reconnect backoff', () => {
  const none = { jitter: 0 };

  it('doubles from one second and stops at the ceiling', () => {
    expect([1, 2, 3, 4, 5, 6, 7].map((attempt) => backoffDelay(attempt, none))).toEqual([1000, 2000, 4000, 8000, 16000, 30000, 30000]);
    expect(backoffDelay(50, none)).toBe(30000);
    expect(backoffDelay(0, none)).toBe(1000);
  });

  it('shortens the delay by at most the jitter fraction', () => {
    expect(backoffDelay(3, { jitter: 0.3 }, () => 0)).toBe(4000);
    expect(backoffDelay(3, { jitter: 0.3 }, () => 1)).toBe(2800);
    expect(backoffDelay(3, { jitter: 0.3 }, () => 0.5)).toBe(3400);
  });

  it('honours custom bounds', () => {
    expect(backoffDelay(4, { baseMs: 500, maxMs: 3000, jitter: 0 })).toBe(3000);
    expect(backoffDelay(2, { baseMs: 500, maxMs: 3000, jitter: 0 })).toBe(1000);
  });
});

describe('download file names', () => {
  it('reads quoted, unquoted and extended names', () => {
    expect(fileNameFromDisposition('attachment; filename="CS101_Midterm_all.zip"')).toBe('CS101_Midterm_all.zip');
    expect(fileNameFromDisposition('attachment; filename=summary.csv')).toBe('summary.csv');
    expect(fileNameFromDisposition("attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.csv")).toBe('résumé.csv');
  });

  it('strips directories and characters that are unsafe in a file name', () => {
    expect(fileNameFromDisposition('attachment; filename="../../etc/passwd"')).toBe('passwd');
    expect(fileNameFromDisposition('attachment; filename="..\\\\..\\\\boot.ini"')).toBe('boot.ini');
    expect(fileNameFromDisposition('attachment; filename="a<b>:c?.csv"')).toBe('abc.csv');
    expect(fileNameFromDisposition('attachment; filename=".hidden"')).toBe('hidden');
  });

  it('returns null when there is no usable name', () => {
    expect(fileNameFromDisposition(null)).toBeNull();
    expect(fileNameFromDisposition('attachment')).toBeNull();
    expect(fileNameFromDisposition('attachment; filename=""')).toBeNull();
  });
});

describe('source line helpers', () => {
  it('splits source the way an editor numbers it', () => {
    expect(splitLines('a\nb\n')).toEqual(['a', 'b']);
    expect(splitLines('a\r\nb')).toEqual(['a', 'b']);
    expect(splitLines('a\n\nb')).toEqual(['a', '', 'b']);
    expect(splitLines('')).toEqual(['']);
  });

  it('expands inclusive ranges and ignores malformed ones', () => {
    expect([...highlightedLines([[2, 4], null, [7, 7]])]).toEqual([2, 3, 4, 7]);
    expect([...highlightedLines([[0, 2]])]).toEqual([1, 2]);
    expect(highlightedLines([[5, 3]]).size).toBe(0);
    expect(highlightedLines([[1.5, 3] as unknown as [number, number]]).size).toBe(0);
    expect(highlightedLines([[1, 10_000_000]]).size).toBeLessThanOrEqual(5001);
  });

  it('picks one side of the similarity regions and describes them', () => {
    const regions = [
      { a: [3, 9] as [number, number], b: [5, 11] as [number, number] },
      { a: [14, 14] as [number, number], b: null },
    ];
    expect(regionsFor(regions, 'a')).toEqual([
      [3, 9],
      [14, 14],
    ]);
    expect(regionsFor(regions, 'b')).toEqual([[5, 11]]);
    expect(describeRanges(regionsFor(regions, 'a'))).toBe('3–9, 14');
    expect(describeRanges([])).toBe('none');
  });

  it('keeps each region together as a pair of corresponding ranges', () => {
    const regions = [
      { a: [3, 9] as [number, number], b: [20, 26] as [number, number] },
      { a: [14, 14] as [number, number], b: null },
      { a: [30, 34] as [number, number], b: [5, 9] as [number, number] },
    ];
    // The second region has only one side, so it is not a pair; numbering has no gap.
    expect(regionPairs(regions)).toEqual([
      { number: 1, a: [3, 9], b: [20, 26] },
      { number: 2, a: [30, 34], b: [5, 9] },
    ]);
    // A block that moved keeps its own partner: the pairing is by region, not by position in the file.
    expect(regionPairs(regions).map((pair) => `${describeRange(pair.a)} = ${describeRange(pair.b)}`)).toEqual(['3–9 = 20–26', '30–34 = 5–9']);
    expect(describeRange([7, 7])).toBe('7');
    expect(regionPairs([])).toEqual([]);
  });
});

describe('problems from error details', () => {
  it('reads lists of strings and of field problems', () => {
    expect(problemsFromDetails(['Unknown limit x', ''])).toEqual(['Unknown limit x']);
    expect(problemsFromDetails([{ field: 'body.minutes', problem: 'Input should be greater than 0' }, { problem: 'No field' }])).toEqual([
      'body.minutes: Input should be greater than 0',
      'No field',
    ]);
  });

  it('ignores shapes it does not know', () => {
    expect(problemsFromDetails(null)).toEqual([]);
    expect(problemsFromDetails({ state: 'SUBMITTED' })).toEqual([]);
    expect(problemsFromDetails([42, null, { other: true }])).toEqual([]);
  });
});
