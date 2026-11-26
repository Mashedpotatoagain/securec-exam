import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { StatusBadge } from '../../components/Badge';
import { Button, LinkButton } from '../../components/Button';
import { EmptyState, ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { Checkbox, SelectField, TextArea } from '../../components/Form';
import { DescriptionList, Section } from '../../components/Layout';
import { DataTable, Pagination, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { can } from '../../lib/capabilities';
import { saveBlob } from '../../lib/download';
import { formatDateTime, stringifyDetails } from '../../lib/format';
import {
  categoryLabel,
  describeAction,
  describeCapabilityStatus,
  describeConfidence,
  describeIncidentStatus,
  describeSessionState,
  describeSeverity,
  INCIDENT_STATUS_OPTIONS,
  reviewDecisionLabel,
  SEVERITY_OPTIONS,
} from '../../lib/labels';
import { describeServerPage } from '../../lib/table';
import { backend } from '../../services/api';
import { REVIEW_DECISIONS, type IncidentDetail, type ReviewDecision } from '../../types/api';
import { useExam } from './ExamLayout';

/** Categories the server can raise, for the filter. Unknown ones still appear in the table. */
const CATEGORY_OPTIONS = [
  'EXAM_FOCUS_LOST',
  'APPLICATION_SWITCH_CONFIRMED',
  'EXTERNAL_PASTE_BLOCKED',
  'UNUSUAL_CODE_INSERTION',
  'REMOTE_ACCESS_INDICATOR',
  'VIRTUALIZATION_INDICATOR',
  'PROHIBITED_APPLICATION_INDICATOR',
  'DISPLAY_CONFIGURATION_CHANGED',
  'SCREEN_LOCKED',
  'SYSTEM_SLEEP',
  'HEARTBEAT_MISSING',
  'NETWORK_DISCONNECTED',
  'APPLICATION_CRASHED',
  'SESSION_RECOVERY_REQUESTED',
  'DUPLICATE_SESSION_ATTEMPT',
  'UNAUTHORIZED_API_REQUEST',
  'CLIENT_VERSION_REJECTED',
  'CLOCK_SKEW_DETECTED',
  'OFFLINE_REVISIONS_SYNCED',
  'EMERGENCY_EXIT',
  'SESSION_SUSPENDED',
  'EXAM_AUTO_FINALIZED',
];

/** Decisions for which the API requires an explanation of at least this many characters. */
export const NOTES_REQUIRED_FOR: readonly ReviewDecision[] = ['FALSE_POSITIVE', 'CONFIRMED_VIOLATION'];
export const MIN_NOTES_LENGTH = 10;

export function reviewNotesProblem(decision: string, notes: string): string | null {
  if ((NOTES_REQUIRED_FOR as readonly string[]).includes(decision) && notes.trim().length < MIN_NOTES_LENGTH) {
    return `Explain this decision in at least ${MIN_NOTES_LENGTH} characters.`;
  }
  if (decision === 'NOTE' && notes.trim().length === 0) return 'Write the note.';
  return null;
}

const PAGE_SIZE = 50;

export function IncidentsTab() {
  const { exam } = useExam();
  const { incidentId } = useParams();
  const notify = useToast();
  const exporting = useAction();
  const [status, setStatus] = useState('');
  const [category, setCategory] = useState('');
  const [severity, setSeverity] = useState('');
  const [openOnly, setOpenOnly] = useState(false);
  const [page, setPage] = useState(1);
  const list = useResource(
    (signal) => backend.listIncidents(exam.id, { status, category, severity, open_only: openOnly || undefined, page, page_size: PAGE_SIZE }, signal),
    [exam.id, status, category, severity, openOnly, page],
  );

  function filter(apply: () => void) {
    apply();
    setPage(1);
  }

  async function exportReport() {
    const file = await exporting.run(() => backend.exportIncidents(exam.id));
    if (file) {
      saveBlob(file.blob, file.fileName ?? 'incidents.csv');
      notify('Incident report downloaded.');
    }
  }

  return (
    <div className={`grid gap-4 ${incidentId ? '2xl:grid-cols-2' : ''}`}>
      <Section
        title="Incidents"
        description="Grouped security events for a person to review. An incident is not a finding of misconduct until a reviewer confirms it."
        actions={
          <>
            <Button size="sm" onClick={list.reload} busy={list.refreshing} busyLabel="Refreshing…">
              Refresh
            </Button>
            {can(exam.capabilities, 'EXPORT_INCIDENTS') ? (
              <Button size="sm" onClick={() => void exportReport()} busy={exporting.pending} busyLabel="Preparing…">
                Export incident report (CSV)
              </Button>
            ) : null}
          </>
        }
      >
        <ErrorNotice error={exporting.error} className="mb-3" />
        <div className="mb-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <SelectField
            label="Status"
            value={status}
            onChange={(event) => filter(() => setStatus(event.target.value))}
            placeholder="Any status"
            options={INCIDENT_STATUS_OPTIONS.map((value) => ({ value, label: describeIncidentStatus(value).label }))}
          />
          <SelectField
            label="Category"
            value={category}
            onChange={(event) => filter(() => setCategory(event.target.value))}
            placeholder="Any category"
            options={CATEGORY_OPTIONS.map((value) => ({ value, label: categoryLabel(value) }))}
          />
          <SelectField
            label="Severity"
            value={severity}
            onChange={(event) => filter(() => setSeverity(event.target.value))}
            placeholder="Any severity"
            options={SEVERITY_OPTIONS.map((value) => ({ value, label: describeSeverity(value).label }))}
          />
          <div className="self-end pb-1.5">
            <Checkbox label="Only incidents awaiting a decision" checked={openOnly} onChange={(event) => filter(() => setOpenOnly(event.target.checked))} />
          </div>
        </div>

        <ResourceView resource={list} label="Loading incidents…">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title={data.total === 0 && !status && !category && !severity && !openOnly ? 'No incidents have been recorded' : 'No incidents match these filters'} />
            ) : (
              <>
                <DataTable caption="Incidents of this examination">
                  <thead>
                    <tr>
                      <Th>Student</Th>
                      <Th>Category</Th>
                      <Th>Severity</Th>
                      <Th>Confidence</Th>
                      <Th>Status</Th>
                      <Th>Events</Th>
                      <Th>Last update</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((incident) => (
                      <tr key={incident.id} className={incident.id === incidentId ? 'bg-info-bg/50' : 'hover:bg-raised'}>
                        <Td>
                          <span className="font-medium">{incident.roll_number || '—'}</span> {incident.name}
                        </Td>
                        <Td>
                          <Link to={`/exams/${exam.id}/incidents/${incident.id}`} aria-current={incident.id === incidentId ? 'true' : undefined}>
                            {categoryLabel(incident.category)}
                          </Link>
                        </Td>
                        <Td>
                          <StatusBadge status={describeSeverity(incident.severity)} />
                        </Td>
                        <Td>
                          <StatusBadge status={describeConfidence(incident.confidence)} />
                        </Td>
                        <Td>
                          <StatusBadge status={describeIncidentStatus(incident.status)} />
                        </Td>
                        <Td className="tabular">{incident.event_count}</Td>
                        <Td className="tabular whitespace-nowrap">{formatDateTime(incident.updated_at)}</Td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
                <Pagination {...describeServerPage(data.page, data.page_size, data.total, data.items.length)} onPage={setPage} noun="incidents" />
              </>
            )
          }
        </ResourceView>
      </Section>

      {incidentId ? <IncidentPanel key={incidentId} incidentId={incidentId} onReviewed={list.reload} /> : null}
    </div>
  );
}

function IncidentPanel({ incidentId, onReviewed }: { incidentId: string; onReviewed: () => void }) {
  const { exam } = useExam();
  const navigate = useNavigate();
  const incident = useResource((signal) => backend.getIncident(incidentId, signal), [incidentId]);
  const heading = useRef<HTMLDivElement>(null);

  // Move focus to the detail when it opens, so keyboard and screen reader users land on it.
  useEffect(() => {
    heading.current?.focus();
  }, [incidentId]);

  return (
    <div ref={heading} tabIndex={-1} className="min-w-0">
      <Section
        title="Incident detail"
        actions={
          <Button size="sm" onClick={() => navigate(`/exams/${exam.id}/incidents`)}>
            Close detail
          </Button>
        }
      >
        <ResourceView resource={incident} label="Loading the incident…">
          {(data) => (
            <IncidentBody
              incident={data}
              onReviewed={() => {
                incident.reload();
                onReviewed();
              }}
            />
          )}
        </ResourceView>
      </Section>
    </div>
  );
}

function IncidentBody({ incident, onReviewed }: { incident: IncidentDetail; onReviewed: () => void }) {
  const { exam } = useExam();
  return (
    <div className="space-y-4">
      <DescriptionList
        columns={3}
        items={[
          { label: 'Student', value: `${incident.student.roll_number || '—'} · ${incident.student.name}` },
          { label: 'Session', value: `${incident.session_code} · ${describeSessionState(incident.session_state).label}` },
          { label: 'Category', value: categoryLabel(incident.category) },
          { label: 'Severity', value: <StatusBadge status={describeSeverity(incident.severity)} /> },
          { label: 'Confidence', value: <StatusBadge status={describeConfidence(incident.confidence)} /> },
          { label: 'Status', value: <StatusBadge status={describeIncidentStatus(incident.status)} /> },
          { label: 'Action applied', value: describeAction(incident.enforcement_action).label },
          { label: 'Opened', value: formatDateTime(incident.opened_at) },
          { label: 'Closed', value: formatDateTime(incident.closed_at) },
        ]}
      />
      {incident.summary ? <p className="rounded-md border border-line bg-raised p-2 text-sm">{incident.summary}</p> : null}
      {can(exam.capabilities, 'MONITOR') ? (
        <p>
          <LinkButton size="sm" to={`/exams/${exam.id}/monitor/sessions/${incident.session_id}`}>
            Open the student record
          </LinkButton>
        </p>
      ) : null}

      <div>
        <h3 className="mb-1.5 text-sm font-semibold">Events ({incident.events.length})</h3>
        <p className="mb-2 text-xs text-ink-muted">
          Severity says how serious the event would be if it is what it appears to be. Confidence says how sure the detection is. Read them separately.
        </p>
        {incident.events.length === 0 ? (
          <p className="text-sm text-ink-muted">No events are attached to this incident.</p>
        ) : (
          <ol className="space-y-2">
            {incident.events.map((event) => (
              <li key={event.id} className="rounded-md border border-line p-2 text-sm">
                <p className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium">{categoryLabel(event.category)}</span>
                  <time className="tabular text-xs text-ink-muted" dateTime={event.occurred_at ?? undefined}>
                    {formatDateTime(event.occurred_at ?? event.received_at)}
                  </time>
                </p>
                <dl className="mt-1.5 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-2 lg:grid-cols-3">
                  <Labelled label="Severity">
                    <StatusBadge status={describeSeverity(event.severity)} />
                  </Labelled>
                  <Labelled label="Confidence">
                    <StatusBadge status={describeConfidence(event.confidence)} />
                  </Labelled>
                  <Labelled label="Action applied">{describeAction(event.enforcement_action).label}</Labelled>
                  <Labelled label="Policy action">{describeAction(event.policy_action).label}</Labelled>
                  <Labelled label="Detected by">{event.detection_source || '—'}</Labelled>
                  <Labelled label="Capability">{event.capability_status ? describeCapabilityStatus(event.capability_status).label : '—'}</Labelled>
                  <Labelled label="Reported by">{event.origin || '—'}</Labelled>
                  <Labelled label="Platform">{event.platform || '—'}</Labelled>
                  <Labelled label="Received">{formatDateTime(event.received_at)}</Labelled>
                </dl>
                {stringifyDetails(event.details) && stringifyDetails(event.details) !== '{}' ? (
                  <pre className="mt-1.5 overflow-x-auto rounded border border-line bg-raised p-1.5 font-mono text-xs whitespace-pre-wrap">
                    {stringifyDetails(event.details)}
                  </pre>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </div>

      <div>
        <h3 className="mb-1.5 text-sm font-semibold">Review history ({incident.reviews.length})</h3>
        {incident.reviews.length === 0 ? (
          <p className="text-sm text-ink-muted">No one has reviewed this incident yet.</p>
        ) : (
          <ol className="space-y-2">
            {incident.reviews.map((review) => (
              <li key={review.id} className="rounded-md border border-line p-2 text-sm">
                <p className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium">{reviewDecisionLabel(review.decision)}</span>
                  <span className="text-xs text-ink-muted">
                    {review.reviewer} {'·'} {formatDateTime(review.created_at)}
                  </span>
                </p>
                {review.notes ? <p className="mt-1 break-words whitespace-pre-wrap">{review.notes}</p> : null}
              </li>
            ))}
          </ol>
        )}
      </div>

      <ReviewForm incidentId={incident.id} onReviewed={onReviewed} />
    </div>
  );
}

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <dt className="text-ink-muted">{label}:</dt>
      <dd>{children}</dd>
    </div>
  );
}

function ReviewForm({ incidentId, onReviewed }: { incidentId: string; onReviewed: () => void }) {
  const notify = useToast();
  const action = useAction();
  const [decision, setDecision] = useState<ReviewDecision>('NOTE');
  const [notes, setNotes] = useState('');
  const [touched, setTouched] = useState(false);
  const problem = reviewNotesProblem(decision, notes);
  const notesRequired = (NOTES_REQUIRED_FOR as readonly string[]).includes(decision) || decision === 'NOTE';

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (problem) return;
    const done = await action.run(() => backend.reviewIncident(incidentId, decision, notes.trim()));
    if (done) {
      notify(`Review recorded. The incident is now ${describeIncidentStatus(done.status).label.toLowerCase()}.`);
      setNotes('');
      setDecision('NOTE');
      setTouched(false);
      onReviewed();
    }
  }

  return (
    <form onSubmit={submit} noValidate className="rounded-md border border-line p-3">
      <h3 className="mb-2 text-sm font-semibold">Record a review</h3>
      <div className="grid gap-3 sm:grid-cols-[14rem_1fr]">
        <SelectField
          label="Decision"
          value={decision}
          onChange={(event) => setDecision(event.target.value as ReviewDecision)}
          options={REVIEW_DECISIONS.map((value) => ({ value, label: reviewDecisionLabel(value) }))}
        />
        <TextArea
          label="Notes"
          required={notesRequired}
          rows={3}
          maxLength={4000}
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
          hint={
            (NOTES_REQUIRED_FOR as readonly string[]).includes(decision)
              ? `Required for this decision: at least ${MIN_NOTES_LENGTH} characters explaining it.`
              : 'What you checked and why you decided this. The student may be shown the outcome.'
          }
          error={touched && problem ? problem : undefined}
        />
      </div>
      {decision === 'CONFIRMED_VIOLATION' ? (
        <Notice tone="warning" title="Confirming a violation is a formal finding" className="mt-3">
          Make sure the events above support it and that your institution's procedure has been followed. The student can contest it.
        </Notice>
      ) : null}
      <ErrorNotice error={action.error} className="mt-3" />
      <div className="mt-3">
        <Button type="submit" variant="primary" busy={action.pending} busyLabel="Saving…">
          Record review
        </Button>
      </div>
    </form>
  );
}
