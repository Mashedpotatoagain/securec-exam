/**
 * State of the live monitoring dashboard, as a pure reducer.
 *
 * Rows are keyed by student (`user_id`), not by session: a student who has not
 * joined has no session yet, and the row that later arrives over the socket
 * must replace that placeholder rather than sit beside it.
 */
import type { ExamStatus, MonitorRow, MonitorSocketMessage, OverviewCounts } from '@securec/shared-types';

export const MAX_ALERTS = 200;

export interface AlertItem {
  /** Stable key for rendering; increases with every alert received. */
  seq: number;
  receivedAt: string;
  sessionId: string;
  incidentId: string | null;
  category: string;
  severity: string;
  confidence: string;
  action: string;
}

export interface MonitorState {
  examStatus: ExamStatus | null;
  rows: Record<string, MonitorRow>;
  counts: OverviewCounts | null;
  serverTime: string | null;
  /** Newest first, capped at MAX_ALERTS. */
  alerts: AlertItem[];
  alertSeq: number;
  /** Incremented when the server says incidents or assistance requests changed, to trigger a re-fetch. */
  incidentVersion: number;
  assistanceVersion: number;
  /** True once any complete list of rows has been received. */
  loaded: boolean;
}

export const initialMonitorState: MonitorState = {
  examStatus: null,
  rows: {},
  counts: null,
  serverTime: null,
  alerts: [],
  alertSeq: 0,
  incidentVersion: 0,
  assistanceVersion: 0,
  loaded: false,
};

export type MonitorAction =
  /** A message from the monitoring socket. `receivedAt` is the local clock, used only to time-stamp alerts. */
  | { type: 'socket'; message: MonitorSocketMessage; receivedAt: string; ignoreCounts?: boolean }
  /** The complete table from REST, including students who have not joined. */
  | { type: 'table'; rows: MonitorRow[] }
  /** Counters from REST. */
  | { type: 'overview'; counts: OverviewCounts; serverTime: string; examStatus?: ExamStatus }
  | { type: 'examStatus'; status: ExamStatus }
  | { type: 'clearAlerts' };

function index(rows: readonly MonitorRow[]): Record<string, MonitorRow> {
  const out: Record<string, MonitorRow> = {};
  for (const row of rows) out[row.user_id] = row;
  return out;
}

function withSnapshot(previous: Record<string, MonitorRow>, items: readonly MonitorRow[]): Record<string, MonitorRow> {
  // A snapshot lists every session, but not students who have yet to join.
  // Keep those placeholders; drop any session row the snapshot no longer has.
  const next = index(items);
  for (const row of Object.values(previous)) {
    if (row.state === 'NOT_JOINED' && !(row.user_id in next)) next[row.user_id] = row;
  }
  return next;
}

function withTable(previous: Record<string, MonitorRow>, rows: readonly MonitorRow[]): Record<string, MonitorRow> {
  // REST can be a moment behind the socket. Never let a "not joined" row from
  // REST replace a session row the socket has already delivered.
  const next = index(rows);
  for (const row of rows) {
    const known = previous[row.user_id];
    if (row.state === 'NOT_JOINED' && known && known.state !== 'NOT_JOINED') next[row.user_id] = known;
  }
  return next;
}

function reduceSocket(state: MonitorState, message: MonitorSocketMessage, receivedAt: string, ignoreCounts: boolean): MonitorState {
  switch (message.type) {
    case 'snapshot':
      return {
        ...state,
        examStatus: message.exam_status,
        rows: withSnapshot(state.rows, message.items),
        counts: ignoreCounts && state.counts ? state.counts : message.counts,
        serverTime: message.server_time,
        loaded: true,
      };
    case 'sessions': {
      if (message.items.length === 0) return state;
      const rows = { ...state.rows };
      for (const row of message.items) rows[row.user_id] = row;
      return { ...state, rows };
    }
    case 'overview':
      if (ignoreCounts) return { ...state, serverTime: message.server_time };
      return { ...state, counts: message.counts, serverTime: message.server_time };
    case 'exam':
      return { ...state, examStatus: message.status };
    case 'alert': {
      const seq = state.alertSeq + 1;
      const alert: AlertItem = {
        seq,
        receivedAt,
        sessionId: message.session_id,
        incidentId: message.incident_id ?? null,
        category: message.category,
        severity: message.severity,
        confidence: message.confidence,
        action: message.action,
      };
      return { ...state, alertSeq: seq, alerts: [alert, ...state.alerts].slice(0, MAX_ALERTS) };
    }
    case 'incident':
      return { ...state, incidentVersion: state.incidentVersion + 1 };
    case 'assistance':
      return { ...state, assistanceVersion: state.assistanceVersion + 1 };
    case 'pong':
      return { ...state, serverTime: message.server_time };
    default:
      // A message type added by a newer server: ignore it.
      return state;
  }
}

export function monitorReducer(state: MonitorState, action: MonitorAction): MonitorState {
  switch (action.type) {
    case 'socket':
      return reduceSocket(state, action.message, action.receivedAt, action.ignoreCounts ?? false);
    case 'table':
      return { ...state, rows: withTable(state.rows, action.rows), loaded: true };
    case 'overview':
      return {
        ...state,
        counts: action.counts,
        serverTime: action.serverTime,
        examStatus: action.examStatus ?? state.examStatus,
      };
    case 'examStatus':
      return { ...state, examStatus: action.status };
    case 'clearAlerts':
      return { ...state, alerts: [] };
    default:
      return state;
  }
}

export function selectRows(state: MonitorState): MonitorRow[] {
  return Object.values(state.rows);
}

/** Find the row of a session, for naming the student in an alert. */
export function rowForSession(state: MonitorState, sessionId: string): MonitorRow | undefined {
  return Object.values(state.rows).find((row) => row.id === sessionId);
}

export interface CounterDefinition {
  key: keyof OverviewCounts;
  label: string;
  /** Counters that need attention when they are not zero. */
  attention?: 'warning' | 'danger';
}

/** The counters shown above the table, in reading order. */
export const COUNTERS: readonly CounterDefinition[] = [
  { key: 'registered', label: 'Registered' },
  { key: 'not_joined', label: 'Not joined' },
  { key: 'in_preflight', label: 'Running checks' },
  { key: 'waiting_room', label: 'Waiting room' },
  { key: 'writing', label: 'Writing' },
  { key: 'inactive', label: 'Inactive', attention: 'warning' },
  { key: 'disconnected', label: 'Disconnected', attention: 'warning' },
  { key: 'suspended', label: 'Suspended', attention: 'danger' },
  { key: 'recovery_pending', label: 'Awaiting recovery', attention: 'warning' },
  { key: 'pending_incidents', label: 'Pending incidents', attention: 'danger' },
  { key: 'submitted', label: 'Submitted' },
  { key: 'auto_submitted', label: 'Auto-submitted' },
  { key: 'auto_finalized', label: 'Auto-finalised', attention: 'warning' },
  { key: 'expired', label: 'Expired' },
];
