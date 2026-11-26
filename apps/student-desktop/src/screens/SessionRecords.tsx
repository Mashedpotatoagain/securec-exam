/**
 * Transparency: what has been recorded against the student's own session, and a
 * way to put an objection on the record.
 *
 * An objection is appended to the incident on the server, where the reviewing
 * member of staff sees it. It does not undo an enforcement action; only staff
 * can do that.
 */

import { useCallback, useEffect, useState } from 'react';

import { Dialog } from '../components/Dialog';
import type { IncidentRecord } from '../exam/examApi';

export interface SessionRecordsSource {
  incidentRecords(): Promise<IncidentRecord[]>;
  contestIncident(incidentId: string, statement: string): Promise<void>;
}

const CATEGORY_LABEL: Record<string, string> = {
  EXAM_FOCUS_LOST: 'The examination window lost focus',
  APPLICATION_SWITCH_CONFIRMED: 'A switch to another application',
  EXTERNAL_PASTE_BLOCKED: 'A paste or drop of outside content was blocked',
  UNUSUAL_CODE_INSERTION: 'An unusually large insertion in the editor',
  REMOTE_ACCESS_INDICATOR: 'A sign of remote access',
  VIRTUALIZATION_INDICATOR: 'A sign of a virtual machine',
  PROHIBITED_APPLICATION_INDICATOR: 'A prohibited application was running',
  DISPLAY_CONFIGURATION_CHANGED: 'The connected displays changed',
  SCREEN_LOCKED: 'The screen was locked',
  SYSTEM_SLEEP: 'The computer went to sleep',
  DUPLICATE_SESSION_ATTEMPT: 'A second sign-in or a second copy of the application',
  EMERGENCY_EXIT: 'Emergency exit',
  APPLICATION_CRASHED: 'The application closed unexpectedly',
  HEARTBEAT_MISSING: 'The connection to the server was interrupted',
};

const ACTION_LABEL: Record<string, string> = {
  NONE: 'Recorded only',
  MONITOR_ONLY: 'Recorded only',
  WARN_CONTINUE: 'You were warned',
  WARN_SUSPEND: 'You were warned',
  SUSPEND_PENDING_REVIEW: 'Your session was suspended for review',
  AUTO_FINALIZE: 'Your examination was finalised',
};

const STATUS_LABEL: Record<string, string> = {
  OPEN: 'Waiting for review',
  UNDER_REVIEW: 'Being reviewed',
  ESCALATED: 'Referred to the instructor',
  DISMISSED: 'Dismissed: no action',
  CONFIRMED: 'Upheld by staff',
  RESOLVED: 'Closed',
};

export const MIN_STATEMENT = 5;
export const MAX_STATEMENT = 2000;

function label(table: Record<string, string>, key: string): string {
  return table[key] ?? key.replace(/_/g, ' ').toLowerCase();
}

export function SessionRecordsDialog({ source, onClose }: { source: SessionRecordsSource; onClose: () => void }) {
  const [records, setRecords] = useState<IncidentRecord[] | null>(null);
  const [error, setError] = useState('');
  const [contesting, setContesting] = useState<string | null>(null);
  const [statement, setStatement] = useState('');
  const [sending, setSending] = useState(false);
  const [recorded, setRecorded] = useState<ReadonlySet<string>>(new Set());

  const load = useCallback(() => {
    setError('');
    source.incidentRecords().then(setRecords, (cause: unknown) => {
      setRecords([]);
      setError(cause instanceof Error ? cause.message : 'The records could not be loaded.');
    });
  }, [source]);

  useEffect(load, [load]);

  const text = statement.trim();
  const send = async () => {
    if (!contesting || text.length < MIN_STATEMENT || sending) return;
    setSending(true);
    setError('');
    try {
      await source.contestIncident(contesting, text);
      setRecorded((previous) => new Set(previous).add(contesting));
      setContesting(null);
      setStatement('');
      load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Your objection could not be recorded. Tell the invigilator.');
    } finally {
      setSending(false);
    }
  };

  return (
    <Dialog
      title="Records for your session"
      testId="records-dialog"
      onClose={onClose}
      actions={
        <button type="button" onClick={onClose} data-autofocus={records?.length ? undefined : true}>
          Close
        </button>
      }
    >
      <p>
        These are the incidents recorded against your session. A record is not a finding of misconduct; a person reviews each
        one. You can add an objection, which the reviewer will see.
      </p>
      {error ? (
        <p className="banner banner-error" role="alert">
          {error}
        </p>
      ) : null}
      {records === null ? (
        <p role="status">Loading</p>
      ) : records.length === 0 && !error ? (
        <p role="status" data-testid="records-empty">
          Nothing has been recorded against your session.
        </p>
      ) : (
        <ul className="records" data-testid="records-list">
          {records.map((record) => (
            <li key={record.id}>
              <p>
                <strong>{label(CATEGORY_LABEL, record.category)}</strong>
                {record.event_count > 1 ? ` (${record.event_count} times)` : ''}
              </p>
              <p className="muted">
                {record.opened_at ? new Date(record.opened_at).toLocaleTimeString() : ''} · {label(ACTION_LABEL, record.enforcement_action)} ·{' '}
                {label(STATUS_LABEL, record.status)}
              </p>
              {record.summary ? <p className="muted">{record.summary}</p> : null}
              {recorded.has(record.id) ? (
                <p className="banner banner-ok" role="status">
                  Your objection has been recorded with this incident.
                </p>
              ) : null}
              {contesting === record.id ? (
                <div className="objection">
                  <label htmlFor={`objection-${record.id}`}>Your objection</label>
                  <textarea
                    id={`objection-${record.id}`}
                    value={statement}
                    onChange={(event) => setStatement(event.target.value)}
                    maxLength={MAX_STATEMENT}
                    rows={4}
                    aria-describedby={`objection-hint-${record.id}`}
                    data-testid="objection-text"
                  />
                  <p className="muted" id={`objection-hint-${record.id}`}>
                    Say what happened in your own words. At least {MIN_STATEMENT} characters. It cannot be edited afterwards.
                  </p>
                  <div className="actions">
                    <button type="button" className="primary" disabled={text.length < MIN_STATEMENT || sending} onClick={() => void send()} data-testid="objection-send">
                      {sending ? 'Recording' : 'Record objection'}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setContesting(null);
                        setStatement('');
                      }}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setContesting(record.id);
                    setStatement('');
                  }}
                  data-testid="objection-open"
                >
                  {recorded.has(record.id) ? 'Add another objection' : 'Record an objection'}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}
