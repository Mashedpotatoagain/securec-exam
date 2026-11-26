import type { MonitorRow, MonitorSocketMessage, OverviewCounts } from '@securec/shared-types';
import { describe, expect, it } from 'vitest';
import { COUNTERS, initialMonitorState, MAX_ALERTS, monitorReducer, rowForSession, selectRows, type MonitorState } from './monitorState';

const AT = '2026-03-01T09:00:00.000Z';

function row(overrides: Partial<MonitorRow> & { user_id: string }): MonitorRow {
  return {
    id: `session-${overrides.user_id}`,
    session_code: `S-${overrides.user_id}`,
    name: `Student ${overrides.user_id}`,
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

function absent(userId: string): MonitorRow {
  return row({ user_id: userId, id: null, session_code: '', state: 'NOT_JOINED', connection_status: 'UNKNOWN', platform: '' });
}

function counts(overrides: Partial<OverviewCounts> = {}): OverviewCounts {
  return {
    registered: 0,
    joined: 0,
    not_joined: 0,
    in_preflight: 0,
    waiting_room: 0,
    writing: 0,
    inactive: 0,
    disconnected: 0,
    suspended: 0,
    recovery_pending: 0,
    pending_incidents: 0,
    submitted: 0,
    auto_submitted: 0,
    auto_finalized: 0,
    expired: 0,
    ...overrides,
  };
}

function socket(state: MonitorState, message: MonitorSocketMessage, ignoreCounts = false): MonitorState {
  return monitorReducer(state, { type: 'socket', message, receivedAt: AT, ignoreCounts });
}

describe('snapshot', () => {
  it('loads rows, counters, examination status and server time', () => {
    const next = socket(initialMonitorState, {
      type: 'snapshot',
      exam_status: 'ACTIVE',
      items: [row({ user_id: 'cs001' }), row({ user_id: 'cs002', state: 'WAITING_ROOM' })],
      counts: counts({ registered: 20, joined: 2, not_joined: 18, writing: 1, waiting_room: 1 }),
      server_time: '2026-03-01T09:00:01Z',
    });
    expect(next.loaded).toBe(true);
    expect(next.examStatus).toBe('ACTIVE');
    expect(next.serverTime).toBe('2026-03-01T09:00:01Z');
    expect(next.counts?.not_joined).toBe(18);
    expect(selectRows(next).map((item) => item.user_id).sort()).toEqual(['cs001', 'cs002']);
  });

  it('keeps students who have not joined, which a snapshot never lists', () => {
    const withTable = monitorReducer(initialMonitorState, { type: 'table', rows: [absent('cs001'), absent('cs002'), absent('cs003')] });
    const next = socket(withTable, {
      type: 'snapshot',
      exam_status: 'PUBLISHED',
      items: [row({ user_id: 'cs002', state: 'WAITING_ROOM' })],
      counts: counts({ registered: 3, joined: 1, not_joined: 2 }),
      server_time: AT,
    });
    expect(next.rows.cs001?.state).toBe('NOT_JOINED');
    expect(next.rows.cs002?.state).toBe('WAITING_ROOM');
    expect(next.rows.cs003?.state).toBe('NOT_JOINED');
  });

  it('drops session rows that a later snapshot no longer contains', () => {
    const first = socket(initialMonitorState, {
      type: 'snapshot',
      exam_status: 'ACTIVE',
      items: [row({ user_id: 'cs001' }), row({ user_id: 'cs002' })],
      counts: counts(),
      server_time: AT,
    });
    const second = socket(first, { type: 'snapshot', exam_status: 'ACTIVE', items: [row({ user_id: 'cs001' })], counts: counts(), server_time: AT });
    expect(Object.keys(second.rows)).toEqual(['cs001']);
  });
});

describe('row deltas', () => {
  const base = socket(initialMonitorState, {
    type: 'snapshot',
    exam_status: 'ACTIVE',
    items: [row({ user_id: 'cs001' }), row({ user_id: 'cs002' })],
    counts: counts({ writing: 2 }),
    server_time: AT,
  });

  it('replaces only the rows that changed', () => {
    const next = socket(base, { type: 'sessions', items: [row({ user_id: 'cs002', state: 'EXAM_SUSPENDED', open_incident_count: 1 })] });
    expect(next.rows.cs002?.state).toBe('EXAM_SUSPENDED');
    expect(next.rows.cs002?.open_incident_count).toBe(1);
    // The untouched row is the very same object, so its table row need not re-render.
    expect(next.rows.cs001).toBe(base.rows.cs001);
  });

  it('adds a student who joins after the snapshot, replacing the placeholder', () => {
    const withAbsent = monitorReducer(base, { type: 'table', rows: [...selectRows(base), absent('cs003')] });
    expect(withAbsent.rows.cs003?.id).toBeNull();
    const next = socket(withAbsent, { type: 'sessions', items: [row({ user_id: 'cs003', state: 'PREFLIGHT_PENDING' })] });
    expect(selectRows(next)).toHaveLength(3);
    expect(next.rows.cs003?.state).toBe('PREFLIGHT_PENDING');
    expect(next.rows.cs003?.id).toBe('session-cs003');
  });

  it('returns the same state for an empty batch', () => {
    expect(socket(base, { type: 'sessions', items: [] })).toBe(base);
  });

  it('does not let a stale REST row un-join a student the socket already reported', () => {
    const joined = socket(base, { type: 'sessions', items: [row({ user_id: 'cs003', state: 'WAITING_ROOM' })] });
    const next = monitorReducer(joined, { type: 'table', rows: [row({ user_id: 'cs001' }), row({ user_id: 'cs002' }), absent('cs003')] });
    expect(next.rows.cs003?.state).toBe('WAITING_ROOM');
  });

  it('removes a student whom a complete REST table no longer lists', () => {
    const next = monitorReducer(base, { type: 'table', rows: [row({ user_id: 'cs001' })] });
    expect(Object.keys(next.rows)).toEqual(['cs001']);
  });
});

describe('counters', () => {
  it('updates from overview messages', () => {
    const next = socket(initialMonitorState, { type: 'overview', counts: counts({ writing: 12, suspended: 1 }), server_time: '2026-03-01T09:05:00Z' });
    expect(next.counts).toMatchObject({ writing: 12, suspended: 1 });
    expect(next.serverTime).toBe('2026-03-01T09:05:00Z');
  });

  it('ignores socket counters for a group-limited viewer but accepts them from REST', () => {
    const scoped = monitorReducer(initialMonitorState, { type: 'overview', counts: counts({ registered: 10, writing: 4 }), serverTime: AT });
    const afterSocket = socket(scoped, { type: 'overview', counts: counts({ registered: 40, writing: 31 }), server_time: '2026-03-01T09:06:00Z' }, true);
    expect(afterSocket.counts).toMatchObject({ registered: 10, writing: 4 });
    expect(afterSocket.serverTime).toBe('2026-03-01T09:06:00Z');
    const afterRest = monitorReducer(afterSocket, { type: 'overview', counts: counts({ registered: 10, writing: 5 }), serverTime: AT, examStatus: 'PAUSED' });
    expect(afterRest.counts?.writing).toBe(5);
    expect(afterRest.examStatus).toBe('PAUSED');
  });

  it('defines a label for every counter the dashboard must show', () => {
    const keys = COUNTERS.map((counter) => counter.key);
    for (const required of [
      'registered',
      'waiting_room',
      'writing',
      'inactive',
      'disconnected',
      'suspended',
      'recovery_pending',
      'pending_incidents',
      'submitted',
      'auto_submitted',
      'auto_finalized',
      'not_joined',
    ] as const) {
      expect(keys).toContain(required);
    }
    expect(new Set(keys).size).toBe(keys.length);
  });
});

describe('alerts', () => {
  const alert = (sessionId: string, category = 'EXAM_FOCUS_LOST'): MonitorSocketMessage => ({
    type: 'alert',
    session_id: sessionId,
    group_id: null,
    incident_id: 'incident-1',
    category: category as never,
    severity: 'MEDIUM',
    confidence: 'HIGH',
    action: 'WARN_CONTINUE',
  });

  it('prepends new alerts with a sequence number and the local receive time', () => {
    const one = socket(initialMonitorState, alert('session-cs001'));
    const two = socket(one, alert('session-cs002', 'EXTERNAL_PASTE_BLOCKED'));
    expect(two.alerts.map((item) => item.seq)).toEqual([2, 1]);
    expect(two.alerts[0]).toMatchObject({
      sessionId: 'session-cs002',
      category: 'EXTERNAL_PASTE_BLOCKED',
      severity: 'MEDIUM',
      confidence: 'HIGH',
      action: 'WARN_CONTINUE',
      incidentId: 'incident-1',
      receivedAt: AT,
    });
  });

  it('tolerates an alert without an incident', () => {
    const message = { type: 'alert', session_id: 's', category: 'EMERGENCY_EXIT', severity: 'MEDIUM', confidence: 'CONFIRMED', action: 'NONE' } as unknown as MonitorSocketMessage;
    expect(socket(initialMonitorState, message).alerts[0]?.incidentId).toBeNull();
  });

  it('caps the list so a long examination cannot grow it without bound', () => {
    let state = initialMonitorState;
    for (let index = 0; index < MAX_ALERTS + 25; index += 1) state = socket(state, alert(`session-${index}`));
    expect(state.alerts).toHaveLength(MAX_ALERTS);
    expect(state.alerts[0]?.seq).toBe(MAX_ALERTS + 25);
    expect(state.alertSeq).toBe(MAX_ALERTS + 25);
  });

  it('clears the list on request without resetting the sequence', () => {
    const cleared = monitorReducer(socket(initialMonitorState, alert('s1')), { type: 'clearAlerts' });
    expect(cleared.alerts).toEqual([]);
    expect(socket(cleared, alert('s2')).alerts[0]?.seq).toBe(2);
  });

  it('finds the student of an alert by session', () => {
    const state = socket(initialMonitorState, {
      type: 'snapshot',
      exam_status: 'ACTIVE',
      items: [row({ user_id: 'cs001' })],
      counts: counts(),
      server_time: AT,
    });
    expect(rowForSession(state, 'session-cs001')?.roll_number).toBe('CS001');
    expect(rowForSession(state, 'unknown')).toBeUndefined();
  });
});

describe('other messages', () => {
  it('tracks examination status changes', () => {
    expect(socket(initialMonitorState, { type: 'exam', status: 'PAUSED' }).examStatus).toBe('PAUSED');
  });

  it('bumps a version when incidents or assistance requests change, to trigger a re-fetch', () => {
    const afterIncident = socket(initialMonitorState, { type: 'incident', incident_id: 'i1', status: 'UNDER_REVIEW', group_id: null });
    expect(afterIncident.incidentVersion).toBe(1);
    const afterAssistance = socket(afterIncident, { type: 'assistance', id: 'a1', status: 'OPEN', session_id: 's1', message: 'My screen froze' });
    expect(afterAssistance.assistanceVersion).toBe(1);
    expect(afterAssistance.incidentVersion).toBe(1);
  });

  it('ignores message types it does not know', () => {
    const unknown = { type: 'something_new', value: 1 } as unknown as MonitorSocketMessage;
    expect(socket(initialMonitorState, unknown)).toBe(initialMonitorState);
  });
});
