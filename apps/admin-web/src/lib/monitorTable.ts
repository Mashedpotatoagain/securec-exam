/** Filtering and sorting of the live monitoring table. Pure, so it can be tested without a socket. */
import type { MonitorRow } from '@securec/shared-types';
import { matchesQuery, sortRows, type SortSpec } from './table';

export type IncidentFilter = 'any' | 'open' | 'none';

export interface MonitorFilter {
  query: string;
  /** A group identifier, or '' for every group. */
  groupId: string;
  /** A session state (including NOT_JOINED), or '' for every state. */
  state: string;
  /** A connection status, or '' for every status. */
  connection: string;
  incidents: IncidentFilter;
}

export const EMPTY_MONITOR_FILTER: MonitorFilter = { query: '', groupId: '', state: '', connection: '', incidents: 'any' };

export type MonitorSortKey =
  | 'roll_number'
  | 'name'
  | 'group'
  | 'platform'
  | 'state'
  | 'last_activity'
  | 'connection_status'
  | 'last_autosave_at'
  | 'compile_count'
  | 'open_incident_count'
  | 'submission_status';

/** The most recent sign that the student is working: an interaction, else a code change. */
export function lastActivity(row: MonitorRow): string | null {
  const candidates = [row.last_interaction_at, row.last_code_change_at].filter((value): value is string => Boolean(value));
  if (candidates.length === 0) return null;
  return candidates.reduce((latest, value) => (value > latest ? value : latest));
}

const ACCESSORS: Record<MonitorSortKey, (row: MonitorRow) => unknown> = {
  roll_number: (row) => row.roll_number,
  name: (row) => row.name,
  group: (row) => row.group,
  platform: (row) => row.platform,
  state: (row) => row.state,
  last_activity: (row) => lastActivity(row),
  connection_status: (row) => row.connection_status,
  last_autosave_at: (row) => row.last_autosave_at,
  compile_count: (row) => row.compile_count,
  open_incident_count: (row) => row.open_incident_count,
  submission_status: (row) => row.submission_status,
};

export function filterMonitorRows(rows: readonly MonitorRow[], filter: MonitorFilter): MonitorRow[] {
  return rows.filter((row) => {
    if (!matchesQuery(filter.query, row.name, row.roll_number, row.session_code)) return false;
    if (filter.groupId && row.group_id !== filter.groupId) return false;
    if (filter.state && row.state !== filter.state) return false;
    if (filter.connection && row.connection_status !== filter.connection) return false;
    if (filter.incidents === 'open' && !(row.open_incident_count > 0)) return false;
    if (filter.incidents === 'none' && row.open_incident_count > 0) return false;
    return true;
  });
}

export function sortMonitorRows(rows: readonly MonitorRow[], sort: SortSpec<MonitorSortKey>): MonitorRow[] {
  return sortRows(rows, ACCESSORS[sort.key] ?? ACCESSORS.roll_number, sort.direction);
}

/** "Saved 12 s ago" needs the clock; this part does not: how many revisions are still only on the client. */
export function autosaveSummary(row: MonitorRow): { pending: number; savedAt: string | null } {
  return { pending: row.unsynced_revisions ?? 0, savedAt: row.last_autosave_at ?? null };
}
