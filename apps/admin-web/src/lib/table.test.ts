import type { MonitorRow } from '@securec/shared-types';
import { describe, expect, it } from 'vitest';
import { EMPTY_MONITOR_FILTER, filterMonitorRows, lastActivity, sortMonitorRows } from './monitorTable';
import { compareValues, describeServerPage, matchesQuery, nextSort, paginate, sortRows } from './table';

function row(overrides: Partial<MonitorRow> & { user_id: string }): MonitorRow {
  return {
    id: `session-${overrides.user_id}`,
    session_code: `S-${overrides.user_id}`,
    name: 'Student',
    roll_number: overrides.user_id.toUpperCase(),
    group: 'A',
    group_id: 'group-a',
    platform: 'windows',
    state: 'EXAM_ACTIVE',
    connection_status: 'ONLINE',
    compile_count: 0,
    alert_count: 0,
    open_incident_count: 0,
    submission_status: 'NONE',
    ...overrides,
  };
}

const ROWS: MonitorRow[] = [
  row({ user_id: 'cs010', name: 'Asha Rao', compile_count: 4, last_interaction_at: '2026-03-01T09:10:00Z' }),
  row({ user_id: 'cs002', name: 'Bilal Khan', group: 'B', group_id: 'group-b', state: 'EXAM_SUSPENDED', open_incident_count: 2, compile_count: 11 }),
  row({ user_id: 'cs001', name: 'Chen Wei', connection_status: 'DISCONNECTED', state: 'TEMPORARILY_DISCONNECTED', last_interaction_at: '2026-03-01T09:02:00Z' }),
  row({ user_id: 'cs020', name: 'Divya Menon', id: null, session_code: '', state: 'NOT_JOINED', connection_status: 'UNKNOWN', platform: '' }),
];

describe('sorting', () => {
  it('compares numbers numerically and text naturally', () => {
    expect(compareValues(2, 10)).toBeLessThan(0);
    expect(compareValues('CS2', 'CS10')).toBeLessThan(0);
    expect(compareValues('alpha', 'Beta')).toBeLessThan(0);
  });

  it('sorts in both directions and leaves the input untouched', () => {
    const input = [{ n: 3 }, { n: 1 }, { n: 2 }];
    expect(sortRows(input, (item) => item.n, 'asc').map((item) => item.n)).toEqual([1, 2, 3]);
    expect(sortRows(input, (item) => item.n, 'desc').map((item) => item.n)).toEqual([3, 2, 1]);
    expect(input.map((item) => item.n)).toEqual([3, 1, 2]);
  });

  it('keeps rows without a value last in both directions', () => {
    const input = [{ at: null }, { at: '2026-01-02' }, { at: '' }, { at: '2026-01-01' }, { at: undefined }];
    expect(sortRows(input, (item) => item.at, 'asc').map((item) => item.at)).toEqual(['2026-01-01', '2026-01-02', null, '', undefined]);
    expect(sortRows(input, (item) => item.at, 'desc').map((item) => item.at)).toEqual(['2026-01-02', '2026-01-01', null, '', undefined]);
  });

  it('is stable for equal keys', () => {
    const input = [
      { group: 'A', id: 1 },
      { group: 'B', id: 2 },
      { group: 'A', id: 3 },
    ];
    expect(sortRows(input, (item) => item.group, 'asc').map((item) => item.id)).toEqual([1, 3, 2]);
  });

  it('toggles direction on the same column and resets on another', () => {
    expect(nextSort({ key: 'name', direction: 'asc' }, 'name')).toEqual({ key: 'name', direction: 'desc' });
    expect(nextSort({ key: 'name', direction: 'desc' }, 'name')).toEqual({ key: 'name', direction: 'asc' });
    expect(nextSort({ key: 'name', direction: 'desc' }, 'group')).toEqual({ key: 'group', direction: 'asc' });
  });

  it('sorts the monitoring table by roll number in natural order', () => {
    const sorted = sortMonitorRows(ROWS, { key: 'roll_number', direction: 'asc' });
    expect(sorted.map((item) => item.roll_number)).toEqual(['CS001', 'CS002', 'CS010', 'CS020']);
  });

  it('sorts by last activity with never-active students at the end', () => {
    const newestFirst = sortMonitorRows(ROWS, { key: 'last_activity', direction: 'desc' });
    expect(newestFirst.slice(0, 2).map((item) => item.roll_number)).toEqual(['CS010', 'CS001']);
    const oldestFirst = sortMonitorRows(ROWS, { key: 'last_activity', direction: 'asc' });
    expect(oldestFirst.slice(0, 2).map((item) => item.roll_number)).toEqual(['CS001', 'CS010']);
  });

  it('sorts by counts numerically', () => {
    expect(sortMonitorRows(ROWS, { key: 'compile_count', direction: 'desc' })[0]?.roll_number).toBe('CS002');
    expect(sortMonitorRows(ROWS, { key: 'open_incident_count', direction: 'desc' })[0]?.roll_number).toBe('CS002');
  });

  it('uses the later of interaction and code change as last activity', () => {
    expect(lastActivity(row({ user_id: 'a', last_interaction_at: '2026-03-01T09:00:00Z', last_code_change_at: '2026-03-01T09:05:00Z' }))).toBe(
      '2026-03-01T09:05:00Z',
    );
    expect(lastActivity(row({ user_id: 'b' }))).toBeNull();
  });
});

describe('filtering', () => {
  it('returns everything for the empty filter', () => {
    expect(filterMonitorRows(ROWS, EMPTY_MONITOR_FILTER)).toHaveLength(4);
  });

  it('searches name, roll number and session code without regard to case', () => {
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, query: 'bilal' }).map((item) => item.roll_number)).toEqual(['CS002']);
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, query: ' cs01 ' }).map((item) => item.roll_number)).toEqual(['CS010']);
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, query: 's-cs001' }).map((item) => item.roll_number)).toEqual(['CS001']);
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, query: 'nobody' })).toEqual([]);
  });

  it('filters by group, session status and connection', () => {
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, groupId: 'group-b' }).map((item) => item.roll_number)).toEqual(['CS002']);
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, state: 'NOT_JOINED' }).map((item) => item.roll_number)).toEqual(['CS020']);
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, connection: 'DISCONNECTED' }).map((item) => item.roll_number)).toEqual(['CS001']);
  });

  it('filters by open incidents', () => {
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, incidents: 'open' }).map((item) => item.roll_number)).toEqual(['CS002']);
    expect(filterMonitorRows(ROWS, { ...EMPTY_MONITOR_FILTER, incidents: 'none' })).toHaveLength(3);
  });

  it('combines filters', () => {
    expect(filterMonitorRows(ROWS, { query: 'cs', groupId: 'group-a', state: 'EXAM_ACTIVE', connection: 'ONLINE', incidents: 'none' }).map((item) => item.roll_number)).toEqual([
      'CS010',
    ]);
  });

  it('matches a query against several optional fields', () => {
    expect(matchesQuery('', null, undefined)).toBe(true);
    expect(matchesQuery('rao', 'Asha Rao', null)).toBe(true);
    expect(matchesQuery('rao', null, undefined)).toBe(false);
  });
});

describe('pagination', () => {
  const items = Array.from({ length: 45 }, (_, index) => index + 1);

  it('slices a page and reports its position', () => {
    expect(paginate(items, 2, 20)).toMatchObject({ page: 2, pageCount: 3, total: 45, from: 21, to: 40 });
    expect(paginate(items, 2, 20).items[0]).toBe(21);
    expect(paginate(items, 3, 20).items).toEqual([41, 42, 43, 44, 45]);
    expect(paginate(items, 3, 20)).toMatchObject({ from: 41, to: 45 });
  });

  it('clamps a page beyond the end, as happens when a filter shrinks the list', () => {
    expect(paginate(items, 9, 20)).toMatchObject({ page: 3, from: 41, to: 45 });
    expect(paginate(items, 0, 20).page).toBe(1);
    expect(paginate(items, Number.NaN, 20).page).toBe(1);
  });

  it('handles an empty list', () => {
    expect(paginate([], 1, 25)).toEqual({ items: [], page: 1, pageSize: 25, pageCount: 1, total: 0, from: 0, to: 0 });
  });

  it('never divides by a zero page size', () => {
    expect(paginate(items, 1, 0).pageSize).toBe(1);
  });

  it('describes a page sliced by the server', () => {
    expect(describeServerPage(2, 50, 120, 50)).toEqual({ page: 2, pageSize: 50, pageCount: 3, total: 120, from: 51, to: 100 });
    expect(describeServerPage(3, 50, 120, 20)).toMatchObject({ from: 101, to: 120 });
    expect(describeServerPage(1, 50, 0, 0)).toMatchObject({ pageCount: 1, from: 0, to: 0 });
  });
});
