import type { MonitorRow } from '@securec/shared-types';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge, StatusBadge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal } from '../../components/Dialog';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { SelectField, TextArea, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Pagination, SortableTh, Td } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useNow } from '../../hooks/useNow';
import { useResource } from '../../hooks/useResource';
import { can } from '../../lib/capabilities';
import { formatRelative, formatTime } from '../../lib/format';
import {
  categoryLabel,
  describeAction,
  describeConfidence,
  describeConnection,
  describeSessionState,
  describeSeverity,
  describeSubmissionStatus,
  SESSION_STATE_OPTIONS,
  type Tone,
} from '../../lib/labels';
import { COUNTERS, rowForSession, selectRows, type AlertItem, type MonitorState } from '../../lib/monitorState';
import { EMPTY_MONITOR_FILTER, filterMonitorRows, lastActivity, sortMonitorRows, type MonitorFilter, type MonitorSortKey } from '../../lib/monitorTable';
import { nextSort, paginate, type SortSpec } from '../../lib/table';
import { backend } from '../../services/api';
import type { SocketStatus } from '../../services/monitorSocket';
import { POLL_INTERVAL_MS, useMonitor } from '../../services/useMonitor';
import type { AssistanceRequest } from '../../types/api';
import { useExam } from './ExamLayout';

const CONNECTION_COPY: Record<SocketStatus, { label: string; tone: Tone; detail: string }> = {
  connecting: { label: 'Connecting', tone: 'info', detail: 'Opening the live connection.' },
  live: { label: 'Live', tone: 'success', detail: 'Updates arrive as they happen.' },
  reconnecting: {
    label: 'Reconnecting',
    tone: 'warning',
    detail: `The live connection was lost. Refreshing every ${POLL_INTERVAL_MS / 1000} seconds until it returns.`,
  },
  refused: {
    label: 'Live updates unavailable',
    tone: 'warning',
    detail: `The server refused the live connection. Refreshing every ${POLL_INTERVAL_MS / 1000} seconds instead.`,
  },
  closed: { label: 'Stopped', tone: 'neutral', detail: 'The live connection is closed.' },
};

export function MonitorTab() {
  const { exam, setStatus } = useExam();
  const feed = useMonitor(exam.id, Boolean(exam.assigned_group_id));
  const { state } = feed;
  const now = useNow(5000);

  // The socket can learn of a lifecycle change before this page's own data does.
  useEffect(() => {
    if (state.examStatus && state.examStatus !== exam.status) setStatus(state.examStatus);
  }, [state.examStatus, exam.status, setStatus]);

  const connection = CONNECTION_COPY[feed.socketStatus];

  return (
    <div className="space-y-4">
      <h2 className="sr-only">Live monitoring</h2>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        {/* Only the connection state is a live region; the ticking "last update" text beside it is not. */}
        <span role="status" aria-label="Connection state" className="flex flex-wrap items-center gap-x-3 gap-y-1" data-testid="connection-state">
          <Badge tone={connection.tone}>{connection.label}</Badge>
          <span className="text-ink-muted">{connection.detail}</span>
        </span>
        <span className="text-ink-muted">{feed.updatedAt ? `Last update ${formatRelative(new Date(feed.updatedAt).toISOString(), now)}.` : 'No data yet.'}</span>
        {feed.socketStatus === 'reconnecting' || feed.socketStatus === 'refused' ? (
          <Button size="sm" onClick={feed.socketStatus === 'reconnecting' ? feed.reconnect : feed.refresh}>
            {feed.socketStatus === 'reconnecting' ? 'Reconnect now' : 'Refresh now'}
          </Button>
        ) : null}
      </div>
      <ErrorNotice error={feed.error} onRetry={feed.refresh} />
      {exam.assigned_group_id ? (
        <Notice tone="info" title="You are assigned to one group">
          The counters and the table show that group's students only.
        </Notice>
      ) : null}

      <Counters state={state} />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
        <StudentTable state={state} now={now} />
        <div className="min-w-0 space-y-4 xl:sticky xl:top-3 xl:max-h-[calc(100vh-1.5rem)] xl:self-start xl:overflow-y-auto">
          <AlertFeed state={state} onClear={feed.clearAlerts} />
          <AssistancePanel version={state.assistanceVersion} />
          {can(exam.capabilities, 'ANNOUNCE') ? <AnnouncementPanel /> : null}
        </div>
      </div>
    </div>
  );
}

// ----- counters --------------------------------------------------------------

function Counters({ state }: { state: MonitorState }) {
  if (!state.counts) return <Loading label="Loading the counters…" />;
  const counts = state.counts;
  return (
    <section aria-label="Overview counters">
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        {COUNTERS.map((counter) => {
          const value = counts[counter.key] ?? 0;
          const raised = counter.attention && value > 0;
          const tone = raised ? (counter.attention === 'danger' ? 'border-danger-fg/50 bg-danger-bg text-danger-fg' : 'border-warning-fg/50 bg-warning-bg text-warning-fg') : 'border-line bg-surface text-ink';
          return (
            <div key={counter.key} className={`rounded-md border px-3 py-2 ${tone}`} data-testid={`counter-${counter.key}`}>
              <dt className="text-xs font-medium">
                {counter.label}
                {raised ? <span className="sr-only"> (needs attention)</span> : null}
              </dt>
              <dd className="tabular text-2xl leading-tight font-semibold">
                {raised ? <span aria-hidden="true">{'▲ '}</span> : null}
                {value}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

// ----- student table ---------------------------------------------------------

function StudentTable({ state, now }: { state: MonitorState; now: number }) {
  const { exam } = useExam();
  const groups = useResource((signal) => backend.listGroups(exam.id, signal), [exam.id]);
  const [filter, setFilter] = useState<MonitorFilter>(EMPTY_MONITOR_FILTER);
  const [sort, setSort] = useState<SortSpec<MonitorSortKey>>({ key: 'roll_number', direction: 'asc' });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const rows = useMemo(() => selectRows(state), [state]);
  const visible = useMemo(() => sortMonitorRows(filterMonitorRows(rows, filter), sort), [rows, filter, sort]);
  const slice = paginate(visible, page, pageSize);
  const filtered = visible.length !== rows.length;

  function change(update: Partial<MonitorFilter>) {
    setFilter((current) => ({ ...current, ...update }));
    setPage(1);
  }

  const header = (key: MonitorSortKey, label: string) => (
    <SortableTh sortKey={key} sort={sort} onSort={(next) => setSort(nextSort(sort, next))}>
      {label}
    </SortableTh>
  );

  return (
    <Section
      title="Students"
      description={filtered ? `${visible.length} of ${rows.length} students match the filters.` : `${rows.length} students.`}
      actions={
        filtered ? (
          <Button size="sm" onClick={() => change(EMPTY_MONITOR_FILTER)}>
            Clear filters
          </Button>
        ) : undefined
      }
    >
      <div className="mb-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5">
        <TextField
          label="Search"
          type="search"
          value={filter.query}
          onChange={(event) => change({ query: event.target.value })}
          placeholder="Name, roll number or session code"
        />
        <SelectField
          label="Group"
          value={filter.groupId}
          onChange={(event) => change({ groupId: event.target.value })}
          placeholder="Every group"
          options={(groups.data ?? []).map((group) => ({ value: group.id, label: group.name }))}
        />
        <SelectField
          label="Session status"
          value={filter.state}
          onChange={(event) => change({ state: event.target.value })}
          placeholder="Any status"
          options={SESSION_STATE_OPTIONS.map((value) => ({ value, label: describeSessionState(value).label }))}
        />
        <SelectField
          label="Connection"
          value={filter.connection}
          onChange={(event) => change({ connection: event.target.value })}
          placeholder="Any connection"
          options={['ONLINE', 'WARNING', 'DISCONNECTED', 'UNKNOWN'].map((value) => ({ value, label: describeConnection(value).label }))}
        />
        <SelectField
          label="Incidents"
          value={filter.incidents}
          onChange={(event) => change({ incidents: event.target.value as MonitorFilter['incidents'] })}
          options={[
            { value: 'any', label: 'With or without incidents' },
            { value: 'open', label: 'With open incidents' },
            { value: 'none', label: 'Without open incidents' },
          ]}
        />
      </div>

      {!state.loaded ? (
        <Loading label="Loading students…" />
      ) : (
        <>
          <DataTable caption="Students in this examination, updated live">
            <thead>
              <tr>
                {header('roll_number', 'Roll number')}
                {header('name', 'Name')}
                {header('group', 'Group')}
                {header('platform', 'Platform')}
                {header('state', 'Session')}
                {header('last_activity', 'Last activity')}
                {header('connection_status', 'Connection')}
                {header('last_autosave_at', 'Autosave')}
                {header('compile_count', 'Compiles')}
                {header('open_incident_count', 'Incidents')}
                {header('submission_status', 'Submission')}
              </tr>
            </thead>
            <tbody>
              {slice.items.length === 0 ? (
                <tr>
                  <Td colSpan={11} className="text-ink-muted">
                    {rows.length === 0 ? 'No students are registered for this examination.' : 'No students match these filters.'}
                  </Td>
                </tr>
              ) : (
                slice.items.map((row) => <StudentRow key={row.user_id} row={row} now={now} examId={exam.id} />)
              )}
            </tbody>
          </DataTable>
          <Pagination
            {...slice}
            onPage={setPage}
            pageSizes={[25, 50, 100, 250]}
            onPageSize={(size) => {
              setPageSize(size);
              setPage(1);
            }}
            noun="students"
          />
        </>
      )}
    </Section>
  );
}

function StudentRow({ row, now, examId }: { row: MonitorRow; now: number; examId: string }) {
  const activity = lastActivity(row);
  const pending = row.unsynced_revisions ?? 0;
  const joined = row.id !== null && row.state !== 'NOT_JOINED';
  return (
    <tr className="hover:bg-raised">
      <Td className="font-medium whitespace-nowrap">
        {joined ? <Link to={`/exams/${examId}/monitor/sessions/${row.id}`}>{row.roll_number || 'No roll number'}</Link> : row.roll_number || '—'}
      </Td>
      <Td className="whitespace-nowrap">{row.name}</Td>
      <Td>{row.group || '—'}</Td>
      <Td className="whitespace-nowrap">{row.platform || '—'}</Td>
      <Td>
        <StatusBadge status={describeSessionState(row.state)} />
      </Td>
      <Td className="tabular whitespace-nowrap">{formatRelative(activity, now)}</Td>
      <Td>{joined ? <StatusBadge status={describeConnection(row.connection_status)} /> : '—'}</Td>
      <Td className="tabular whitespace-nowrap">
        {joined ? (
          <>
            {row.last_autosave_at ? formatRelative(row.last_autosave_at, now) : 'Nothing saved'}
            {pending > 0 ? (
              <span className="ml-1.5">
                <Badge tone="warning">{pending} unsynced</Badge>
              </span>
            ) : null}
          </>
        ) : (
          '—'
        )}
      </Td>
      <Td className="tabular">
        {row.compile_count}
        {row.compile_error_count ? <span className="text-ink-muted"> ({row.compile_error_count} failed)</span> : null}
      </Td>
      <Td className="tabular whitespace-nowrap">
        {row.open_incident_count > 0 ? <Badge tone="danger">{row.open_incident_count} open</Badge> : <span className="text-ink-muted">None</span>}
        {row.alert_count > 0 ? (
          <span className="ml-1.5 text-ink-muted">
            {row.alert_count} {row.alert_count === 1 ? 'alert' : 'alerts'}
          </span>
        ) : null}
      </Td>
      <Td>
        <StatusBadge status={describeSubmissionStatus(row.submission_status)} />
      </Td>
    </tr>
  );
}

// ----- alerts ----------------------------------------------------------------

function describeAlert(alert: AlertItem, row: MonitorRow | undefined): string {
  const who = row ? `${row.roll_number || row.name} ${row.name}` : 'A student';
  return `${who}: ${categoryLabel(alert.category)}. Severity ${describeSeverity(alert.severity).label}, confidence ${describeConfidence(alert.confidence).label}.`;
}

function AlertFeed({ state, onClear }: { state: MonitorState; onClear: () => void }) {
  const { exam } = useExam();
  const review = can(exam.capabilities, 'REVIEW_INCIDENTS');
  const latest = state.alerts[0];

  return (
    <Section
      title="Alerts"
      description="Security events as they are reported. An alert is an indicator for a person to assess, not a finding."
      actions={
        state.alerts.length > 0 ? (
          <Button size="sm" onClick={onClear}>
            Clear list
          </Button>
        ) : undefined
      }
    >
      {/* Announces each new alert once, without re-reading the whole list. */}
      <p className="sr-only" aria-live="polite" aria-atomic="true">
        {latest ? `New alert. ${describeAlert(latest, rowForSession(state, latest.sessionId))}` : ''}
      </p>
      {state.alerts.length === 0 ? (
        <p className="text-sm text-ink-muted">No alerts since this page was opened.</p>
      ) : (
        <ol className="max-h-96 space-y-2 overflow-y-auto pr-1" aria-label="Alerts, newest first">
          {state.alerts.map((alert) => {
            const row = rowForSession(state, alert.sessionId);
            return (
              <li key={alert.seq} className="rounded-md border border-line bg-raised p-2 text-sm">
                <p className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium">{categoryLabel(alert.category)}</span>
                  <time className="tabular text-xs text-ink-muted" dateTime={alert.receivedAt}>
                    {formatTime(alert.receivedAt)}
                  </time>
                </p>
                <p className="mt-0.5">
                  <Link to={`/exams/${exam.id}/monitor/sessions/${alert.sessionId}`}>{row ? `${row.roll_number} · ${row.name}` : 'Open student'}</Link>
                </p>
                <dl className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                  <div className="flex items-center gap-1">
                    <dt className="text-ink-muted">Severity</dt>
                    <dd>
                      <StatusBadge status={describeSeverity(alert.severity)} />
                    </dd>
                  </div>
                  <div className="flex items-center gap-1">
                    <dt className="text-ink-muted">Confidence</dt>
                    <dd>
                      <StatusBadge status={describeConfidence(alert.confidence)} />
                    </dd>
                  </div>
                  <div className="flex items-center gap-1">
                    <dt className="text-ink-muted">Action taken</dt>
                    <dd>{describeAction(alert.action).label}</dd>
                  </div>
                </dl>
                {review && alert.incidentId ? (
                  <p className="mt-1 text-xs">
                    <Link to={`/exams/${exam.id}/incidents/${alert.incidentId}`}>Open the incident</Link>
                  </p>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </Section>
  );
}

// ----- assistance ------------------------------------------------------------

function AssistancePanel({ version }: { version: number }) {
  const { exam } = useExam();
  const requests = useResource((signal) => backend.listAssistance(exam.id, '', signal), [exam.id, version]);
  const [responding, setResponding] = useState<AssistanceRequest | null>(null);
  const [showResolved, setShowResolved] = useState(false);
  const all = requests.data ?? [];
  const open = all.filter((request) => request.status !== 'RESOLVED');
  const shown = showResolved ? all : open;

  return (
    <Section
      title="Assistance requests"
      description={`${open.length} waiting for a reply.`}
      actions={
        <Button size="sm" onClick={() => setShowResolved((value) => !value)} aria-pressed={showResolved}>
          {showResolved ? 'Hide resolved' : 'Show resolved'}
        </Button>
      }
    >
      <p className="sr-only" aria-live="polite">
        {open.length > 0 ? `${open.length} assistance ${open.length === 1 ? 'request is' : 'requests are'} waiting.` : ''}
      </p>
      <ErrorNotice error={requests.error} onRetry={requests.reload} className="mb-2" />
      {requests.loading ? (
        <Loading />
      ) : shown.length === 0 ? (
        <p className="text-sm text-ink-muted">{all.length === 0 ? 'No student has asked for help.' : 'Every request has been resolved.'}</p>
      ) : (
        <ul className="max-h-80 space-y-2 overflow-y-auto pr-1">
          {shown.map((request) => (
            <li key={request.id} className="rounded-md border border-line bg-raised p-2 text-sm">
              <p className="flex flex-wrap items-baseline justify-between gap-2">
                <Link to={`/exams/${exam.id}/monitor/sessions/${request.session_id}`} className="font-medium">
                  {request.roll_number} {'·'} {request.name}
                </Link>
                <time className="tabular text-xs text-ink-muted" dateTime={request.created_at ?? undefined}>
                  {formatTime(request.created_at)}
                </time>
              </p>
              <p className="mt-1 break-words whitespace-pre-wrap">{request.message}</p>
              {request.response ? <p className="mt-1 text-xs text-ink-muted">Reply: {request.response}</p> : null}
              <p className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
                <Badge tone={request.status === 'OPEN' ? 'warning' : request.status === 'ACKNOWLEDGED' ? 'info' : 'success'}>
                  {request.status === 'OPEN' ? 'Open' : request.status === 'ACKNOWLEDGED' ? 'Acknowledged' : 'Resolved'}
                </Badge>
                {request.status !== 'RESOLVED' ? (
                  <Button size="sm" onClick={() => setResponding(request)} aria-label={`Respond to ${request.name}`}>
                    Respond
                  </Button>
                ) : null}
              </p>
            </li>
          ))}
        </ul>
      )}
      {responding ? <RespondDialog request={responding} onClose={() => setResponding(null)} onDone={requests.reload} /> : null}
    </Section>
  );
}

function RespondDialog({ request, onClose, onDone }: { request: AssistanceRequest; onClose: () => void; onDone: () => void }) {
  const { exam } = useExam();
  const notify = useToast();
  const action = useAction();
  const [response, setResponse] = useState(request.response ?? '');

  async function send(status: 'ACKNOWLEDGED' | 'RESOLVED') {
    const done = await action.run(() => backend.respondAssistance(exam.id, request.id, { response: response.trim(), status }));
    if (done) {
      notify(status === 'RESOLVED' ? 'Request resolved.' : 'Request acknowledged.');
      onDone();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={`Respond to ${request.name}`}
      description={`Roll number ${request.roll_number || 'not set'}. The reply is shown in the student's application.`}
      size="md"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button onClick={() => void send('ACKNOWLEDGED')} disabled={action.pending}>
            Acknowledge
          </Button>
          <Button variant="primary" onClick={() => void send('RESOLVED')} busy={action.pending}>
            Resolve
          </Button>
        </>
      }
    >
      <p className="mb-3 rounded-md border border-line bg-raised p-2 text-sm break-words whitespace-pre-wrap">{request.message}</p>
      <TextArea
        label="Reply"
        rows={3}
        maxLength={1000}
        value={response}
        onChange={(event) => setResponse(event.target.value)}
        hint="Optional. Do not include hints about the questions."
      />
      <ErrorNotice error={action.error} className="mt-3" />
    </Modal>
  );
}

// ----- announcements ---------------------------------------------------------

function AnnouncementPanel() {
  const { exam } = useExam();
  const notify = useToast();
  const announcements = useResource((signal) => backend.listAnnouncements(exam.id, signal), [exam.id]);
  const [body, setBody] = useState('');
  const [confirming, setConfirming] = useState(false);
  const broadcast = (announcements.data ?? []).filter((item) => item.target_session_id === null).slice(0, 5);
  const scope = exam.assigned_group_id ? 'every student in your group' : 'every student';

  return (
    <Section title="Announcement" description={`Sent to ${scope} who has joined.`}>
      <TextArea label="Message" rows={3} maxLength={2000} value={body} onChange={(event) => setBody(event.target.value)} />
      <div className="mt-2">
        <Button variant="primary" disabled={!body.trim()} onClick={() => setConfirming(true)}>
          Send announcement
        </Button>
      </div>
      <ErrorNotice error={announcements.error} onRetry={announcements.reload} className="mt-3" />
      {broadcast.length > 0 ? (
        <div className="mt-3">
          <h3 className="text-xs font-semibold text-ink-muted">Recent announcements</h3>
          <ul className="mt-1 space-y-1.5">
            {broadcast.map((item) => (
              <li key={item.id} className="text-sm">
                <span className="tabular text-xs text-ink-muted">
                  {formatTime(item.created_at)} {'·'} {item.sender}
                </span>
                <span className="block break-words whitespace-pre-wrap">{item.body}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {confirming ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setConfirming(false))}
          title={`Send this announcement to ${scope}?`}
          description="It appears immediately in the student application and cannot be recalled."
          confirmLabel="Send announcement"
          onConfirm={async () => {
            await backend.announce(exam.id, body.trim());
            notify('Announcement sent.');
            setBody('');
            announcements.reload();
          }}
        >
          <p className="rounded-md border border-line bg-raised p-2 text-sm break-words whitespace-pre-wrap">{body.trim()}</p>
        </ConfirmDialog>
      ) : null}
    </Section>
  );
}
