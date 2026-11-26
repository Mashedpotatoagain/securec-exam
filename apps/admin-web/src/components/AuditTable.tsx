import { formatDateTime, humanise, stringifyDetails } from '../lib/format';
import { roleLabel } from '../lib/labels';
import type { AuditEntry } from '../types/api';
import { DataTable, Td, Th } from './Table';

function roles(value: AuditEntry['actor_roles']): string {
  if (!value) return '—';
  const list = Array.isArray(value) ? value : String(value).split(',');
  return (
    list
      .map((role) => role.trim())
      .filter(Boolean)
      .map(roleLabel)
      .join(', ') || '—'
  );
}

interface AuditTableProps {
  entries: readonly AuditEntry[];
  caption: string;
  showExam?: boolean;
  /** Also show each actor's user identifier, which is what the system-wide log filters by. */
  showActorId?: boolean;
}

/** Audit entries, newest first. Details are shown as text exactly as recorded. */
export function AuditTable({ entries, caption, showExam = false, showActorId = false }: AuditTableProps) {
  return (
    <DataTable caption={caption}>
      <thead>
        <tr>
          <Th>Time</Th>
          <Th>Action</Th>
          <Th>By</Th>
          <Th>Object</Th>
          {showExam ? <Th>Examination</Th> : null}
          {showExam ? <Th>Address</Th> : null}
          <Th>Details</Th>
        </tr>
      </thead>
      <tbody>
        {entries.map((entry) => {
          const details = stringifyDetails(entry.details);
          return (
            <tr key={entry.id}>
              <Td className="tabular whitespace-nowrap">{formatDateTime(entry.occurred_at)}</Td>
              <Td>
                <span className="font-medium">{humanise(entry.action)}</span>
                <span className="block font-mono text-xs text-ink-muted">{entry.action}</span>
              </Td>
              <Td>
                <span className="font-medium">{entry.actor_name || (entry.actor_id ? 'Unknown user' : 'System')}</span>
                <span className="block text-xs text-ink-muted">{roles(entry.actor_roles)}</span>
                {entry.actor_email || entry.actor_id ? (
                  <span className="block font-mono text-xs break-all text-ink-muted">{entry.actor_email || entry.actor_id}</span>
                ) : null}
                {showActorId && entry.actor_id && entry.actor_email ? (
                  <span className="block font-mono text-xs break-all text-ink-muted select-all" title="User identifier">
                    {entry.actor_id}
                  </span>
                ) : null}
              </Td>
              <Td>
                {entry.object_type ? humanise(entry.object_type) : '—'}
                {entry.object_id ? <span className="block font-mono text-xs break-all text-ink-muted">{entry.object_id}</span> : null}
              </Td>
              {showExam ? <Td className="font-mono text-xs break-all">{entry.exam_id ?? '—'}</Td> : null}
              {showExam ? <Td className="font-mono text-xs">{entry.ip_address ?? '—'}</Td> : null}
              <Td className="max-w-md font-mono text-xs break-words">{details && details !== '{}' && details !== 'null' ? details : '—'}</Td>
            </tr>
          );
        })}
      </tbody>
    </DataTable>
  );
}
