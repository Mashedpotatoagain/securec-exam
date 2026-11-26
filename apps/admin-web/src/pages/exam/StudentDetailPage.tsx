import { useEffect, useId, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Badge, StatusBadge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { CodeView } from '../../components/CodeView';
import { ConfirmDialog, Modal, type ReasonRequirement } from '../../components/Dialog';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { Checkbox, TextArea } from '../../components/Form';
import { DescriptionList, Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useNow } from '../../hooks/useNow';
import { useResource } from '../../hooks/useResource';
import { can, SESSION_ACTION_REASON, sessionActions, type SessionAction } from '../../lib/capabilities';
import { formatBytes, formatDateTime, formatDuration, formatRelative, formatTime, humanise, stringifyDetails } from '../../lib/format';
import {
  categoryLabel,
  describeAction,
  describeCapabilityStatus,
  describeCompile,
  describeConfidence,
  describeConnection,
  describeIncidentStatus,
  describeSessionState,
  describeSeverity,
  describeSubmissionType,
} from '../../lib/labels';
import { backend } from '../../services/api';
import type { Revision, SessionCode, SessionDetail } from '../../types/api';
import { useExam } from './ExamLayout';

const REFRESH_MS = 10_000;

type ConfirmableAction = Exclude<SessionAction, 'viewCode' | 'recoverySubmission'>;

interface ActionCopy {
  button: string;
  title: (name: string) => string;
  description: string;
  confirm: string;
  danger?: boolean;
  reason: ReasonRequirement;
  done: string;
}

function requirement(action: SessionAction, label: string, hint: string, maxLength = 500): ReasonRequirement {
  const rule = SESSION_ACTION_REASON[action];
  return { label, required: rule.required, minLength: rule.minLength, maxLength, hint };
}

const ACTIONS: Record<ConfirmableAction, ActionCopy> = {
  message: {
    button: 'Send message',
    title: (name) => `Send a message to ${name}`,
    description: 'The message appears in the student application. It is not a warning and has no effect on the session.',
    confirm: 'Send message',
    reason: requirement('message', 'Message', 'Do not include hints about the questions.', 2000),
    done: 'Message sent.',
  },
  warn: {
    button: 'Send warning',
    title: (name) => `Send a formal warning to ${name}`,
    description: 'Shown to the student as a formal warning, separately from ordinary messages. It is recorded in the audit log.',
    confirm: 'Send warning',
    reason: requirement('warn', 'Warning text', 'Say what was observed and what the student must do.', 2000),
    done: 'Warning sent.',
  },
  suspend: {
    button: 'Suspend',
    title: (name) => `Suspend ${name}?`,
    description: 'Editing, compiling and submitting are blocked until staff resume the session. The examination clock keeps running.',
    confirm: 'Suspend session',
    danger: true,
    reason: requirement('suspend', 'Reason', 'Required. Shown to the student and recorded on the timeline.'),
    done: 'Session suspended.',
  },
  resume: {
    button: 'Resume',
    title: (name) => `Resume the session of ${name}?`,
    description: 'The student can edit again immediately.',
    confirm: 'Resume session',
    reason: requirement('resume', 'Reason', 'Optional. Recorded on the timeline.'),
    done: 'Session resumed.',
  },
  approveRecovery: {
    button: 'Approve recovery',
    title: (name) => `Allow ${name} to continue?`,
    description: 'The student is waiting for approval after a crash, restart or change of device. Check their identity before approving.',
    confirm: 'Approve recovery',
    reason: requirement('approveRecovery', 'Reason', 'Optional. Recorded on the timeline.'),
    done: 'Recovery approved.',
  },
  admit: {
    button: 'Admit',
    title: (name) => `Admit ${name} to the examination?`,
    description: 'The student is in the waiting room after late entry closed. Admitting starts their examination now, within the remaining time.',
    confirm: 'Admit student',
    reason: requirement('admit', 'Reason', 'Required. Recorded on the timeline.'),
    done: 'Student admitted.',
  },
  finalize: {
    button: 'Finalise',
    title: (name) => `Finalise the examination of ${name}?`,
    description: 'The session ends now and the latest saved work is submitted. Only an instructor can reopen it.',
    confirm: 'Finalise session',
    danger: true,
    reason: requirement('finalize', 'Reason', 'Required. Stored with the submission.'),
    done: 'Session finalised.',
  },
  reinstate: {
    button: 'Reinstate',
    title: (name) => `Reopen the examination of ${name}?`,
    description: 'The student can continue while time remains. The earlier submission is kept and the next one will supersede it.',
    confirm: 'Reinstate session',
    reason: requirement('reinstate', 'Reason', 'Required. Recorded on the timeline.'),
    done: 'Session reinstated.',
  },
};

async function perform(action: ConfirmableAction, sessionId: string, text: string): Promise<void> {
  switch (action) {
    case 'message':
      await backend.messageSession(sessionId, text, false);
      return;
    case 'warn':
      await backend.messageSession(sessionId, text, true);
      return;
    case 'suspend':
      await backend.suspendSession(sessionId, text);
      return;
    case 'resume':
      await backend.resumeSession(sessionId, text);
      return;
    case 'approveRecovery':
      await backend.approveRecovery(sessionId, text);
      return;
    case 'admit':
      await backend.admitSession(sessionId, text);
      return;
    case 'finalize':
      await backend.finalizeSession(sessionId, text);
      return;
    case 'reinstate':
      await backend.reinstateSession(sessionId, text);
      return;
  }
}

export function StudentDetailPage() {
  const { sessionId = '' } = useParams();
  return <StudentDetail key={sessionId} sessionId={sessionId} />;
}

function StudentDetail({ sessionId }: { sessionId: string }) {
  const { exam } = useExam();
  const notify = useToast();
  const detail = useResource((signal) => backend.sessionDetail(sessionId, signal), [sessionId]);
  const now = useNow(5000);
  const [pending, setPending] = useState<ConfirmableAction | null>(null);
  const [recovering, setRecovering] = useState(false);
  const { reload } = detail;

  // Keep the record fresh while it is on screen. Reading it is not audited; reading code is, and never happens here.
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') reload();
    }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [reload]);

  const back = (
    <p className="mb-2 text-sm">
      <Link to={`/exams/${exam.id}/monitor`}>Back to the monitor</Link>
    </p>
  );

  if (!detail.data) {
    return (
      <div>
        {back}
        {detail.error ? <ErrorNotice error={detail.error} onRetry={detail.reload} /> : <Loading label="Loading the student record…" />}
      </div>
    );
  }

  const data = detail.data;
  const session = data.session;
  const capabilities = data.can.length > 0 ? data.can : exam.capabilities;
  const actions = sessionActions(capabilities, { state: session?.state, examStatus: exam.status });
  const confirmable = actions.filter((action): action is ConfirmableAction => action !== 'viewCode' && action !== 'recoverySubmission');
  const name = data.student.name || 'this student';
  const copy = pending ? ACTIONS[pending] : null;
  const questionLabel = (questionId: string | null | undefined) => {
    const question = data.questions.find((item) => item.id === questionId);
    return question ? `${question.label} ${question.title}` : '—';
  };

  return (
    <div className="space-y-4">
      {back}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="text-lg font-semibold text-ink">
          {data.student.roll_number ? `${data.student.roll_number} · ` : ''}
          {data.student.name}
        </h2>
        {session ? <StatusBadge status={describeSessionState(session.state)} /> : null}
        {session ? <StatusBadge status={describeConnection(session.connection_status)} /> : null}
        <Button size="sm" onClick={detail.reload}>
          Refresh
        </Button>
        <span className="text-xs text-ink-muted">Refreshes every {REFRESH_MS / 1000} seconds.</span>
      </div>
      <ErrorNotice error={detail.error} onRetry={detail.reload} />
      {session?.reason ? (
        <Notice tone="info" title="Reason recorded for the current state">
          {session.reason}
        </Notice>
      ) : null}

      <Section title="Actions" description="Every action is recorded in the audit log with your name.">
        {confirmable.length === 0 && !actions.includes('recoverySubmission') ? (
          <p className="text-sm text-ink-muted">No actions are available to you for a session in this state.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {confirmable.map((action) => (
              <Button key={action} variant={ACTIONS[action].danger ? 'danger' : 'secondary'} onClick={() => setPending(action)}>
                {ACTIONS[action].button}
              </Button>
            ))}
            {actions.includes('recoverySubmission') ? <Button onClick={() => setRecovering(true)}>Recovery submission</Button> : null}
          </div>
        )}
      </Section>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Identity">
          <DescriptionList
            items={[
              { label: 'Name', value: data.student.name || '—' },
              { label: 'Roll number', value: data.student.roll_number || '—' },
              { label: 'Email', value: data.student.email || '—' },
              { label: 'Registration number', value: data.student.registration_number || '—' },
              { label: 'Department', value: data.student.department || '—' },
              { label: 'Semester', value: data.student.semester || '—' },
              { label: 'Section', value: data.student.section || '—' },
              { label: 'Group', value: session?.group || '—' },
              { label: 'Session code', value: session?.session_code || '—' },
              { label: 'Platform', value: [session?.platform, session?.os_version].filter(Boolean).join(' · ') || '—' },
              { label: 'Application version', value: session?.app_version || '—' },
            ]}
          />
        </Section>

        <Section title="Activity summary">
          {session ? (
            <DescriptionList
              columns={3}
              items={[
                { label: 'Started', value: formatDateTime(session.started_at) },
                { label: 'Deadline', value: formatDateTime(session.deadline_at) },
                { label: 'Ended', value: formatDateTime(session.ended_at) },
                { label: 'Last heartbeat', value: formatRelative(session.last_heartbeat_at, now) },
                { label: 'Last interaction', value: formatRelative(session.last_interaction_at, now) },
                { label: 'Last code change', value: formatRelative(session.last_code_change_at, now) },
                { label: 'Last autosave', value: formatRelative(session.last_autosave_at, now) },
                { label: 'Unsynced revisions', value: session.unsynced_revisions ?? 0 },
                { label: 'Active editing time', value: formatDuration(session.active_edit_seconds) },
                { label: 'Current question', value: questionLabel(session.current_question_id) },
                { label: 'Compiles', value: `${session.compile_count} (${session.compile_error_count ?? 0} failed)` },
                { label: 'Successful runs', value: session.run_success_count ?? 0 },
                { label: 'Pastes blocked', value: session.paste_block_count ?? 0 },
                { label: 'Focus losses', value: session.focus_loss_count ?? 0 },
                { label: 'Alerts', value: session.alert_count },
                { label: 'Open incidents', value: session.open_incident_count },
              ]}
            />
          ) : (
            <p className="text-sm text-ink-muted">No session record.</p>
          )}
        </Section>
      </div>

      <Section title="Timeline" description="Every change of state, oldest first.">
        {data.timeline.length === 0 ? (
          <p className="text-sm text-ink-muted">No state changes recorded.</p>
        ) : (
          <DataTable caption="State transitions">
            <thead>
              <tr>
                <Th>Time</Th>
                <Th>From</Th>
                <Th>To</Th>
                <Th>By</Th>
                <Th>Reason</Th>
              </tr>
            </thead>
            <tbody>
              {data.timeline.map((entry, index) => (
                <tr key={index}>
                  <Td className="tabular whitespace-nowrap">{formatDateTime(entry.at)}</Td>
                  <Td>{entry.from ? describeSessionState(entry.from).label : '—'}</Td>
                  <Td>
                    <StatusBadge status={describeSessionState(entry.to)} />
                  </Td>
                  <Td>{humanise(entry.actor)}</Td>
                  <Td>{entry.reason || '—'}</Td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </Section>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Connection history" description="Changes of connection status, oldest first.">
          {data.connection_history.length === 0 ? (
            <p className="text-sm text-ink-muted">No changes recorded.</p>
          ) : (
            <DataTable caption="Connection history" className="max-h-72 overflow-y-auto">
              <thead>
                <tr>
                  <Th>Time</Th>
                  <Th>Status</Th>
                </tr>
              </thead>
              <tbody>
                {data.connection_history.map((entry, index) => (
                  <tr key={index}>
                    <Td className="tabular whitespace-nowrap">{formatDateTime(entry.at)}</Td>
                    <Td>
                      <StatusBadge status={describeConnection(entry.status)} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )}
        </Section>

        <Section title="Compilations" description="The 50 most recent compile and run requests.">
          {data.compilations.length === 0 ? (
            <p className="text-sm text-ink-muted">Nothing compiled yet.</p>
          ) : (
            <DataTable caption="Compilations" className="max-h-72 overflow-y-auto">
              <thead>
                <tr>
                  <Th>Time</Th>
                  <Th>Kind</Th>
                  <Th>Question</Th>
                  <Th>Status</Th>
                  <Th>Result</Th>
                </tr>
              </thead>
              <tbody>
                {data.compilations.map((job) => (
                  <tr key={job.job_id}>
                    <Td className="tabular whitespace-nowrap">{formatTime(job.created_at)}</Td>
                    <Td>{humanise(job.kind)}</Td>
                    <Td>{questionLabel(job.question_id)}</Td>
                    <Td>{humanise(job.status)}</Td>
                    <Td>
                      <StatusBadge status={describeCompile(job.compile_outcome)} />
                      {job.warning_count ? <span className="ml-1.5 text-xs text-ink-muted">{job.warning_count} warnings</span> : null}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )}
        </Section>
      </div>

      <Section title="Pre-examination checks" description="The latest result of each capability check reported for this session.">
        {data.capabilities.length === 0 ? (
          <p className="text-sm text-ink-muted">No checks reported.</p>
        ) : (
          <DataTable caption="Capability and preflight results">
            <thead>
              <tr>
                <Th>Check</Th>
                <Th>Status</Th>
                <Th>Mandatory</Th>
                <Th>Outcome</Th>
                <Th>Detail</Th>
                <Th>Reported</Th>
              </tr>
            </thead>
            <tbody>
              {data.capabilities.map((check) => (
                <tr key={check.key}>
                  <Td className="font-medium">{humanise(check.key)}</Td>
                  <Td>
                    <StatusBadge status={describeCapabilityStatus(check.status)} />
                  </Td>
                  <Td>{check.mandatory ? 'Yes' : 'No'}</Td>
                  <Td>
                    {check.waived ? (
                      <Badge tone="info">Waived</Badge>
                    ) : check.passed === true ? (
                      <Badge tone="success">Passed</Badge>
                    ) : check.passed === false ? (
                      <Badge tone="danger">Failed</Badge>
                    ) : (
                      <Badge tone="neutral">Not decided</Badge>
                    )}
                  </Td>
                  <Td>{check.detail || '—'}</Td>
                  <Td className="tabular whitespace-nowrap">{formatDateTime(check.reported_at)}</Td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </Section>

      <Section title="Incidents">
        {data.incidents.length === 0 ? (
          <p className="text-sm text-ink-muted">No incidents for this session.</p>
        ) : (
          <DataTable caption="Incidents of this session">
            <thead>
              <tr>
                <Th>Category</Th>
                <Th>Severity</Th>
                <Th>Confidence</Th>
                <Th>Status</Th>
                <Th>Events</Th>
                <Th>Opened</Th>
              </tr>
            </thead>
            <tbody>
              {data.incidents.map((incident) => (
                <tr key={incident.id}>
                  <Td className="font-medium">
                    {can(capabilities, 'REVIEW_INCIDENTS') ? (
                      <Link to={`/exams/${exam.id}/incidents/${incident.id}`}>{categoryLabel(incident.category)}</Link>
                    ) : (
                      categoryLabel(incident.category)
                    )}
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
                  <Td className="tabular whitespace-nowrap">{formatDateTime(incident.opened_at)}</Td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </Section>

      <Section title="Security events" description="The 300 most recent events, newest first. Severity is how serious the event would be; confidence is how sure the detection is.">
        {data.events.length === 0 ? (
          <p className="text-sm text-ink-muted">No events reported.</p>
        ) : (
          <DataTable caption="Security events of this session" className="max-h-96 overflow-y-auto">
            <thead>
              <tr>
                <Th>Time</Th>
                <Th>Category</Th>
                <Th>Severity</Th>
                <Th>Confidence</Th>
                <Th>Action applied</Th>
                <Th>Source</Th>
                <Th>Details</Th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((event) => (
                <tr key={event.id}>
                  <Td className="tabular whitespace-nowrap">{formatTime(event.occurred_at ?? event.received_at)}</Td>
                  <Td className="font-medium">{categoryLabel(event.category)}</Td>
                  <Td>
                    <StatusBadge status={describeSeverity(event.severity)} />
                  </Td>
                  <Td>
                    <StatusBadge status={describeConfidence(event.confidence)} />
                  </Td>
                  <Td>{describeAction(event.enforcement_action).label}</Td>
                  <Td>{event.detection_source || '—'}</Td>
                  <Td className="max-w-xs font-mono text-xs break-words">{stringifyDetails(event.details) || '—'}</Td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </Section>

      <Section title="Submissions">
        {data.submissions.length === 0 ? (
          <p className="text-sm text-ink-muted">Nothing submitted yet.</p>
        ) : (
          <DataTable caption="Submissions of this session">
            <thead>
              <tr>
                <Th>Submitted</Th>
                <Th>Type</Th>
                <Th>Receipt</Th>
                <Th>Current</Th>
                <Th>Reason</Th>
              </tr>
            </thead>
            <tbody>
              {data.submissions.map((submission) => (
                <tr key={submission.id}>
                  <Td className="tabular whitespace-nowrap">{formatDateTime(submission.submitted_at)}</Td>
                  <Td>
                    <StatusBadge status={describeSubmissionType(submission.type)} />
                  </Td>
                  <Td className="font-mono">{submission.receipt_code}</Td>
                  <Td>{submission.is_current ? <Badge tone="success">Current</Badge> : <Badge tone="neutral">Superseded</Badge>}</Td>
                  <Td>{submission.termination_reason || '—'}</Td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </Section>

      {actions.includes('viewCode') ? <CodeSection sessionId={sessionId} detail={data} /> : null}

      {copy && pending ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setPending(null))}
          title={copy.title(name)}
          description={copy.description}
          confirmLabel={copy.confirm}
          variant={copy.danger ? 'danger' : 'primary'}
          reason={copy.reason}
          onConfirm={async (text) => {
            await perform(pending, sessionId, text);
            notify(copy.done);
            detail.reload();
          }}
        />
      ) : null}

      {recovering ? <RecoveryDialog sessionId={sessionId} detail={data} onClose={() => setRecovering(false)} onDone={detail.reload} /> : null}
    </div>
  );
}

// ----- code ------------------------------------------------------------------

function revisionSummary(revision: Revision): string {
  return `Revision ${revision.revision_no} · ${formatBytes(revision.size_bytes)} · received ${formatDateTime(revision.server_received_at)}${
    revision.verified ? '' : ' · not verified'
  }${revision.quarantined ? ' · quarantined' : ''}`;
}

/**
 * The student's latest saved code. Loading it writes an audit record on the
 * server, so it is fetched only when the "View code" button is pressed.
 */
function CodeSection({ sessionId, detail }: { sessionId: string; detail: SessionDetail }) {
  const action = useAction();
  const [code, setCode] = useState<SessionCode | null>(null);
  const [includeQuarantined, setIncludeQuarantined] = useState(false);
  const student = detail.student.roll_number || detail.student.name;
  const label = (questionId: string) => {
    const question = detail.questions.find((item) => item.id === questionId);
    return question ? `${question.label}. ${question.title}` : 'Question';
  };

  async function load() {
    const result = await action.run(() => backend.sessionCode(sessionId, includeQuarantined));
    if (result) setCode(result);
  }

  return (
    <Section title="Code" description="The latest revision the server has acknowledged for each question.">
      <Notice tone="info" title="Viewing code is recorded">
        Each time you load this student's code, an entry with your name is written to the audit log.
      </Notice>
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <Button variant="primary" onClick={() => void load()} busy={action.pending} busyLabel="Loading code…">
          {code ? 'Reload code' : 'View code'}
        </Button>
        <Checkbox
          label="Include quarantined revisions"
          hint="Work that arrived while the session was suspended, awaiting recovery or ended."
          checked={includeQuarantined}
          onChange={(event) => setIncludeQuarantined(event.target.checked)}
        />
        {code ? <Button onClick={() => setCode(null)}>Hide code</Button> : null}
      </div>
      <ErrorNotice error={action.error} className="mt-3" />
      {code ? (
        <div className="mt-4 space-y-4">
          {code.revisions.length === 0 ? <p className="text-sm text-ink-muted">No code has been saved for this session.</p> : null}
          {code.revisions.map((revision) => (
            <div key={revision.id}>
              <h3 className="text-sm font-semibold text-ink">{label(revision.question_id)}</h3>
              <p className="mb-1 text-xs text-ink-muted">{revisionSummary(revision)}</p>
              <CodeView source={revision.source ?? ''} label={`${student}, ${label(revision.question_id)}`} />
            </div>
          ))}
          {code.quarantined ? (
            <div>
              <h3 className="text-sm font-semibold text-ink">Quarantined revisions</h3>
              {code.quarantined.length === 0 ? (
                <p className="text-sm text-ink-muted">None.</p>
              ) : (
                <div className="mt-2 space-y-4">
                  {code.quarantined.map((revision) => (
                    <div key={revision.id}>
                      <p className="mb-1 text-xs text-ink-muted">
                        {label(revision.question_id)} {'·'} {revisionSummary(revision)}
                      </p>
                      <CodeView source={revision.source ?? ''} label={`${student}, ${label(revision.question_id)}, quarantined revision ${revision.revision_no}`} />
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : null}
        </div>
      ) : null}
    </Section>
  );
}

// ----- recovery submission ---------------------------------------------------

function RecoveryDialog({ sessionId, detail, onClose, onDone }: { sessionId: string; detail: SessionDetail; onClose: () => void; onDone: () => void }) {
  const notify = useToast();
  const load = useAction();
  const submit = useAction();
  const formId = useId();
  const [code, setCode] = useState<SessionCode | null>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [touched, setTouched] = useState(false);
  const [previewing, setPreviewing] = useState<Revision | null>(null);

  const candidates = (questionId: string): Revision[] => {
    if (!code) return [];
    const seen = new Set<string>();
    return [...code.revisions, ...(code.quarantined ?? [])].filter((revision) => {
      if (revision.question_id !== questionId || seen.has(revision.id)) return false;
      seen.add(revision.id);
      return true;
    });
  };

  const revisionIds = Object.values(chosen).filter(Boolean);
  const reasonProblem = reason.trim().length < 3 ? 'Enter a reason of at least 3 characters.' : '';
  const selectionProblem = revisionIds.length === 0 ? 'Choose a revision for at least one question.' : '';

  async function send(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (reasonProblem || selectionProblem) return;
    const receipt = await submit.run(() => backend.recoverySubmission(sessionId, revisionIds, reason.trim()));
    if (receipt) {
      notify(`Recovery submission created. Receipt ${receipt.receipt_code}.`);
      onDone();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={`Recovery submission for ${detail.student.name}`}
      description="Replace files of the final submission with stored revisions, for example work that reached the server after the deadline because of a network failure. The original submission is kept."
      size="lg"
      busy={submit.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={submit.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={submit.pending} disabled={!code}>
            Create recovery submission
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={send} noValidate className="space-y-3">
        {!code ? (
          <>
            <Notice tone="info" title="Loading the stored revisions is recorded">
              Choosing revisions means reading this student's code. An entry with your name is written to the audit log.
            </Notice>
            <Button variant="primary" onClick={() => void load.run(() => backend.sessionCode(sessionId, true)).then((result) => result && setCode(result))} busy={load.pending} busyLabel="Loading…">
              Load stored revisions
            </Button>
            <ErrorNotice error={load.error} />
          </>
        ) : (
          <>
            {detail.questions.map((question) => {
              const options = candidates(question.id);
              const name = `recovery-${question.id}`;
              return (
                <fieldset key={question.id} className="rounded-md border border-line p-3">
                  <legend className="px-1 text-sm font-semibold">
                    {question.label}. {question.title}
                  </legend>
                  <div className="space-y-1.5 text-sm">
                    <label className="flex items-start gap-2">
                      <input
                        type="radio"
                        name={name}
                        className="mt-0.5 size-4 accent-accent"
                        checked={!chosen[question.id]}
                        onChange={() => setChosen((current) => ({ ...current, [question.id]: '' }))}
                      />
                      <span>Keep the file from the current submission</span>
                    </label>
                    {options.map((revision) => (
                      <div key={revision.id} className="flex flex-wrap items-start gap-2">
                        <label className="flex min-w-0 flex-1 items-start gap-2">
                          <input
                            type="radio"
                            name={name}
                            className="mt-0.5 size-4 accent-accent"
                            checked={chosen[question.id] === revision.id}
                            onChange={() => setChosen((current) => ({ ...current, [question.id]: revision.id }))}
                          />
                          <span>{revisionSummary(revision)}</span>
                        </label>
                        <Button size="sm" variant="quiet" onClick={() => setPreviewing(revision)} aria-label={`Show revision ${revision.revision_no} of ${question.label}`}>
                          Show code
                        </Button>
                      </div>
                    ))}
                    {options.length === 0 ? <p className="text-ink-muted">No stored revisions for this question.</p> : null}
                  </div>
                </fieldset>
              );
            })}
            {previewing ? (
              <div>
                <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">{revisionSummary(previewing)}</h3>
                  <Button size="sm" onClick={() => setPreviewing(null)}>
                    Hide code
                  </Button>
                </div>
                <CodeView source={previewing.source ?? ''} label={`revision ${previewing.revision_no}`} maxHeightClass="max-h-64" />
              </div>
            ) : null}
            {touched && selectionProblem ? <Notice tone="danger" role="alert" title={selectionProblem} /> : null}
            <TextArea
              label="Reason"
              required
              rows={3}
              maxLength={500}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              hint="Stored with the new submission and in the audit log."
              error={touched && reasonProblem ? reasonProblem : undefined}
            />
            <ErrorNotice error={submit.error} />
          </>
        )}
      </form>
    </Modal>
  );
}
