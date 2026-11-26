import { useEffect, useState, type FormEvent } from 'react';
import { Badge, StatusBadge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { CodeView } from '../../components/CodeView';
import { Modal } from '../../components/Dialog';
import { EmptyState, ErrorNotice, Loading, Notice, ResourceView } from '../../components/Feedback';
import { Checkbox, SelectField, TextArea, TextField } from '../../components/Form';
import { DescriptionList, Section } from '../../components/Layout';
import { DataTable, Pagination, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { can } from '../../lib/capabilities';
import { saveBlob } from '../../lib/download';
import { formatBytes, formatDateTime, humanise } from '../../lib/format';
import { COMPILE_OPTIONS, describeCompile, describeSubmissionType, SUBMISSION_TYPE_OPTIONS } from '../../lib/labels';
import { describeServerPage, type SortDirection } from '../../lib/table';
import { backend } from '../../services/api';
import type { Download } from '../../services/apiClient';
import type { SubmissionFile, SubmissionRow } from '../../types/api';
import { useExam } from './ExamLayout';

type SubmissionSortKey = 'submitted_at' | 'name' | 'roll_number' | 'email' | 'group' | 'question' | 'compile_status' | 'submission_type' | 'marks_awarded';

const COLUMNS: { key: SubmissionSortKey; label: string }[] = [
  { key: 'submitted_at', label: 'Timestamp' },
  { key: 'name', label: 'Name' },
  { key: 'roll_number', label: 'Roll number' },
  { key: 'email', label: 'Email' },
  { key: 'group', label: 'Group' },
  { key: 'question', label: 'Question' },
  { key: 'compile_status', label: 'Compilation' },
  { key: 'submission_type', label: 'Submission' },
  { key: 'marks_awarded', label: 'Marks' },
];

export function SubmissionsTab() {
  const { exam } = useExam();
  const notify = useToast();
  const mayExport = can(exam.capabilities, 'EXPORT_SUBMISSIONS');
  const mayExportIncidents = can(exam.capabilities, 'EXPORT_INCIDENTS');
  const mayEvaluate = can(exam.capabilities, 'EVALUATE');
  const groups = useResource((signal) => backend.listGroups(exam.id, signal), [exam.id]);
  const exporting = useAction();
  const [exportingWhat, setExportingWhat] = useState('');

  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [groupId, setGroupId] = useState('');
  const [question, setQuestion] = useState('');
  const [compileStatus, setCompileStatus] = useState('');
  const [submissionType, setSubmissionType] = useState('');
  const [includeSuperseded, setIncludeSuperseded] = useState(false);
  const [sort, setSort] = useState<SubmissionSortKey>('roll_number');
  const [order, setOrder] = useState<SortDirection>('asc');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(100);
  const [viewing, setViewing] = useState<{ row: SubmissionRow; file: SubmissionFile | null } | null>(null);
  const viewer = useAction();

  // Fetched from the click itself, never from an effect: every call is an audited view.
  async function openFile(row: SubmissionRow) {
    setViewing({ row, file: null });
    const file = await viewer.run(() => backend.viewSubmissionFile(row.file_id));
    if (file) setViewing((current) => (current && current.row.file_id === row.file_id ? { row, file } : current));
  }

  // Search as the user types, but not on every keystroke.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(search);
      setPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const list = useResource(
    (signal) =>
      backend.listSubmissions(
        exam.id,
        {
          q: query,
          group_id: groupId,
          question,
          compile_status: compileStatus,
          submission_type: submissionType,
          include_superseded: includeSuperseded || undefined,
          sort,
          order,
          page,
          page_size: pageSize,
        },
        signal,
      ),
    [exam.id, query, groupId, question, compileStatus, submissionType, includeSuperseded, sort, order, page, pageSize],
  );

  function filter(apply: () => void) {
    apply();
    setPage(1);
  }

  function sortBy(key: SubmissionSortKey) {
    if (key === sort) setOrder(order === 'asc' ? 'desc' : 'asc');
    else {
      setSort(key);
      setOrder('asc');
    }
    setPage(1);
  }

  async function download(what: string, request: () => Promise<Download>, fallbackName: string) {
    setExportingWhat(what);
    const file = await exporting.run(request);
    setExportingWhat('');
    if (file) {
      saveBlob(file.blob, file.fileName ?? fallbackName);
      notify(`${what} downloaded.`);
    }
  }

  const questionLabels = Array.from({ length: Math.max(exam.question_count, 1) }, (_, index) => `Q${index + 1}`);
  const selectedGroup = (groups.data ?? []).find((group) => group.id === groupId);
  const filtersActive = Boolean(query || groupId || question || compileStatus || submissionType || includeSuperseded);

  return (
    <div className="space-y-4">
      {mayExport || mayExportIncidents ? (
        <Section title="Exports" description="Each download is recorded in the audit log. Files are fetched with your sign-in and saved by the browser.">
          <div className="flex flex-wrap gap-2">
            {mayExport ? (
              <>
                <Button onClick={() => void download('Examination ZIP', () => backend.exportZip(exam.id), 'submissions.zip')} disabled={exporting.pending}>
                  All submissions (ZIP)
                </Button>
                <Button
                  onClick={() => void download(`Group ${selectedGroup?.name ?? ''} ZIP`, () => backend.exportZip(exam.id, { group_id: groupId }), 'group.zip')}
                  disabled={exporting.pending || !groupId}
                  title={groupId ? undefined : 'Choose a group in the filters below first'}
                >
                  {selectedGroup ? `Group ${selectedGroup.name} (ZIP)` : 'Selected group (ZIP)'}
                </Button>
                <Button onClick={() => void download('Summary CSV', () => backend.exportCsv(exam.id, groupId || undefined), 'summary.csv')} disabled={exporting.pending}>
                  Summary (CSV)
                </Button>
                <Button onClick={() => void download('Summary XLSX', () => backend.exportXlsx(exam.id, groupId || undefined), 'summary.xlsx')} disabled={exporting.pending}>
                  Summary (XLSX)
                </Button>
              </>
            ) : null}
            {mayExportIncidents ? (
              <Button onClick={() => void download('Incident report', () => backend.exportIncidents(exam.id), 'incidents.csv')} disabled={exporting.pending}>
                Incident report (CSV)
              </Button>
            ) : null}
          </div>
          <p className="mt-2 text-xs text-ink-muted">
            {groupId
              ? `The group ZIP and the summaries cover group ${selectedGroup?.name ?? ''}.`
              : 'Choose a group in the filters to export one group. Each row of the table has its own student ZIP.'}
          </p>
          {exporting.pending ? (
            <p role="status" className="mt-2 text-sm text-ink-muted">
              Preparing {exportingWhat}…
            </p>
          ) : null}
          <ErrorNotice error={exporting.error} className="mt-3" />
        </Section>
      ) : null}

      <Section
        title="Responses"
        description="One row for each submitted file. Superseded submissions are hidden unless you include them."
        actions={
          <Button size="sm" onClick={list.reload} busy={list.refreshing} busyLabel="Refreshing…">
            Refresh
          </Button>
        }
      >
        <div className="mb-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <TextField label="Search" type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name, roll number or email" />
          <SelectField
            label="Group"
            value={groupId}
            onChange={(event) => filter(() => setGroupId(event.target.value))}
            placeholder="Every group"
            options={(groups.data ?? []).map((group) => ({ value: group.id, label: group.name }))}
          />
          <SelectField
            label="Question"
            value={question}
            onChange={(event) => filter(() => setQuestion(event.target.value))}
            placeholder="Every question"
            options={questionLabels.map((value) => ({ value, label: value }))}
          />
          <SelectField
            label="Compilation result"
            value={compileStatus}
            onChange={(event) => filter(() => setCompileStatus(event.target.value))}
            placeholder="Any result"
            options={COMPILE_OPTIONS.map((value) => ({ value, label: describeCompile(value).label }))}
          />
          <SelectField
            label="Submission status"
            value={submissionType}
            onChange={(event) => filter(() => setSubmissionType(event.target.value))}
            placeholder="Any status"
            options={SUBMISSION_TYPE_OPTIONS.map((value) => ({ value, label: describeSubmissionType(value).label }))}
          />
        </div>
        <div className="mb-3">
          <Checkbox label="Include superseded submissions" checked={includeSuperseded} onChange={(event) => filter(() => setIncludeSuperseded(event.target.checked))} />
        </div>

        <ResourceView resource={list} label="Loading submissions…">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title={filtersActive ? 'No submissions match these filters' : 'No submissions yet'}>
                {filtersActive ? null : 'Submissions appear here as students submit or the examination ends.'}
              </EmptyState>
            ) : (
              <>
                <DataTable caption="Submitted files">
                  <thead>
                    <tr>
                      {COLUMNS.map((column) => {
                        const active = sort === column.key;
                        return (
                          <th
                            key={column.key}
                            scope="col"
                            aria-sort={active ? (order === 'asc' ? 'ascending' : 'descending') : 'none'}
                            className="border-b border-line bg-raised px-1 py-1 text-xs font-semibold whitespace-nowrap text-ink-muted"
                          >
                            <button type="button" onClick={() => sortBy(column.key)} className="inline-flex items-center gap-1 rounded px-1.5 py-1 font-semibold hover:bg-neutral-bg hover:text-ink">
                              {column.label}
                              <span aria-hidden="true" className={active ? 'text-ink' : 'opacity-40'}>
                                {active ? (order === 'asc' ? '▲' : '▼') : '↕'}
                              </span>
                            </button>
                          </th>
                        );
                      })}
                      <Th>Actions</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((row) => (
                      <tr key={row.file_id} className="hover:bg-raised">
                        <Td className="tabular whitespace-nowrap">{formatDateTime(row.submitted_at)}</Td>
                        <Td>{row.name}</Td>
                        <Td className="font-medium whitespace-nowrap">{row.roll_number}</Td>
                        <Td>{row.email}</Td>
                        <Td>{row.group || '—'}</Td>
                        <Td>
                          <span className="font-medium">{row.question}</span> <span className="text-ink-muted">{row.question_title}</span>
                        </Td>
                        <Td>
                          <StatusBadge status={describeCompile(row.compile_status)} />
                          {row.tests_total ? (
                            <span className="tabular ml-1.5 text-xs whitespace-nowrap text-ink-muted">
                              {row.tests_passed ?? 0}/{row.tests_total} tests
                            </span>
                          ) : null}
                        </Td>
                        <Td>
                          <StatusBadge status={describeSubmissionType(row.submission_type)} />
                          {!row.is_current ? (
                            <span className="ml-1.5">
                              <Badge tone="neutral">Superseded</Badge>
                            </span>
                          ) : null}
                          {!row.revision_verified ? (
                            <span className="ml-1.5">
                              <Badge tone="warning">Not verified</Badge>
                            </span>
                          ) : null}
                        </Td>
                        <Td className="tabular">{row.marks_awarded === null ? '—' : row.marks_awarded}</Td>
                        <Td className="whitespace-nowrap">
                          <Button size="sm" variant="quiet" onClick={() => void openFile(row)} aria-label={`View code of ${row.roll_number}, ${row.question}`}>
                            {mayEvaluate ? 'View code and mark' : 'View code'}
                          </Button>
                          {mayExport ? (
                            <>
                              <Button
                                size="sm"
                                variant="quiet"
                                disabled={exporting.pending}
                                onClick={() => void download('Source file', () => backend.downloadSubmissionFile(row.file_id), `${row.roll_number}_${row.question}.c`)}
                                aria-label={`Download the source of ${row.roll_number}, ${row.question}`}
                              >
                                Download source
                              </Button>
                              <Button
                                size="sm"
                                variant="quiet"
                                disabled={exporting.pending}
                                onClick={() => void download(`ZIP for ${row.roll_number}`, () => backend.exportZip(exam.id, { user_id: row.user_id }), `${row.roll_number}.zip`)}
                                aria-label={`Download every file of ${row.roll_number} as a ZIP`}
                              >
                                Student ZIP
                              </Button>
                            </>
                          ) : null}
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
                <Pagination
                  {...describeServerPage(data.page, data.page_size, data.total, data.items.length)}
                  onPage={setPage}
                  pageSize={pageSize}
                  pageSizes={[50, 100, 250, 500]}
                  onPageSize={(size) => {
                    setPageSize(size);
                    setPage(1);
                  }}
                  noun="files"
                />
              </>
            )
          }
        </ResourceView>
      </Section>

      {viewing ? (
        <FileDialog
          row={viewing.row}
          file={viewing.file}
          error={viewer.error}
          onRetry={() => void openFile(viewing.row)}
          onClose={() => setViewing(null)}
          onEvaluated={list.reload}
        />
      ) : null}
    </div>
  );
}

/**
 * One submitted file: its source, the evaluation results and, for those who may
 * evaluate, marks and notes. Opening it is an explicit act: the server records
 * the view in the audit log.
 */
function FileDialog({
  row,
  file,
  error,
  onRetry,
  onClose,
  onEvaluated,
}: {
  row: SubmissionRow;
  file: SubmissionFile | null;
  error: unknown;
  onRetry: () => void;
  onClose: () => void;
  onEvaluated: () => void;
}) {
  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={`${row.roll_number} · ${row.name}: ${row.question} ${row.question_title}`}
      description="Opening this file was recorded in the audit log."
      size="xl"
      footer={<Button onClick={onClose}>Close</Button>}
    >
      {file ? <FileBody file={file} onEvaluated={onEvaluated} /> : error ? <ErrorNotice error={error} onRetry={onRetry} /> : <Loading label="Loading the file…" />}
    </Modal>
  );
}

function FileBody({ file, onEvaluated }: { file: SubmissionFile; onEvaluated: () => void }) {
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="min-w-0">
        <CodeView source={file.source} label={`${file.student.roll_number}, ${file.question}`} maxHeightClass="max-h-[60vh]" />
      </div>
      <div className="min-w-0 space-y-4">
        <DescriptionList
          columns={1}
          items={[
            { label: 'File', value: `${file.filename} · ${formatBytes(file.size_bytes)}` },
            { label: 'Submitted', value: formatDateTime(file.submitted_at) },
            { label: 'Submission', value: <StatusBadge status={describeSubmissionType(file.submission_type)} /> },
            ...(file.termination_reason ? [{ label: 'Reason', value: file.termination_reason }] : []),
            { label: 'Compilation', value: <StatusBadge status={describeCompile(file.compile_status)} /> },
            { label: 'Tests passed', value: file.tests_total ? `${file.tests_passed ?? 0} of ${file.tests_total}` : 'Not evaluated' },
            { label: 'Integrity', value: file.revision_verified ? 'Checksum verified' : 'Not verified (saved offline or recovered)' },
            { label: 'SHA-256', value: <span className="font-mono text-xs break-all">{file.sha256}</span> },
          ]}
        />
        {file.evaluation ? <EvaluationResults file={file} /> : null}
        {file.can_evaluate ? <MarksForm file={file} onEvaluated={onEvaluated} /> : null}
        {!file.can_evaluate && file.marks_awarded !== null ? <p className="text-sm">Marks awarded: {file.marks_awarded}</p> : null}
      </div>
    </div>
  );
}

function EvaluationResults({ file }: { file: SubmissionFile }) {
  const evaluation = file.evaluation;
  if (!evaluation) return null;
  return (
    <div>
      <h3 className="mb-1 text-sm font-semibold">Automatic evaluation</h3>
      <p className="text-xs text-ink-muted">
        {humanise(evaluation.status)} {'·'} {formatDateTime(evaluation.finished_at ?? evaluation.created_at)}
      </p>
      {evaluation.error ? <Notice tone="warning" title="The evaluation reported a problem" className="mt-2">{evaluation.error}</Notice> : null}
      {evaluation.compile.diagnostics ? (
        <details className="mt-2">
          <summary className="cursor-pointer text-sm text-link">Compiler output</summary>
          <pre className="mt-1 max-h-48 overflow-auto rounded-md border border-line bg-raised p-2 font-mono text-xs whitespace-pre-wrap">{evaluation.compile.diagnostics}</pre>
        </details>
      ) : null}
      {evaluation.results.length > 0 ? (
        <DataTable caption="Test results" className="mt-2">
          <thead>
            <tr>
              <Th>Test</Th>
              <Th>Kind</Th>
              <Th>Result</Th>
              <Th>Time</Th>
            </tr>
          </thead>
          <tbody>
            {evaluation.results.map((result) => (
              <tr key={result.position}>
                <Td className="tabular">{result.position}</Td>
                <Td>{result.hidden ? 'Hidden' : 'Sample'}</Td>
                <Td>
                  {result.passed === true ? <Badge tone="success">Passed</Badge> : result.passed === false ? <Badge tone="danger">Failed</Badge> : <Badge tone="neutral">Not checked</Badge>}
                  <span className="ml-1.5 text-xs text-ink-muted">{humanise(result.outcome)}</span>
                </Td>
                <Td className="tabular whitespace-nowrap">{result.cpu_time_ms === null ? '—' : `${result.cpu_time_ms} ms`}</Td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      ) : null}
    </div>
  );
}

function MarksForm({ file, onEvaluated }: { file: SubmissionFile; onEvaluated: () => void }) {
  const notify = useToast();
  const action = useAction();
  const [marks, setMarks] = useState(file.marks_awarded === null ? '' : String(file.marks_awarded));
  const [notes, setNotes] = useState(file.evaluator_notes ?? '');
  const [saved, setSaved] = useState(false);
  const value = marks.trim() === '' ? null : Number(marks);
  const problem = value !== null && (!Number.isFinite(value) || value < 0 || value > 1000) ? 'Enter a number from 0 to 1000, or leave empty.' : '';

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (problem) return;
    const done = await action.run(() => backend.evaluateFile(file.file_id, value, notes.trim()));
    if (done) {
      setSaved(true);
      notify('Marks saved.');
      onEvaluated();
    }
  }

  return (
    <form onSubmit={submit} noValidate className="rounded-md border border-line p-3">
      <h3 className="mb-2 text-sm font-semibold">Marks and notes</h3>
      <div className="space-y-3">
        <TextField
          label="Marks awarded"
          inputMode="decimal"
          value={marks}
          onChange={(event) => {
            setMarks(event.target.value);
            setSaved(false);
          }}
          hint="Leave empty to clear the marks. The server rejects more than the question carries."
          error={problem || undefined}
        />
        <TextArea
          label="Evaluator notes"
          rows={4}
          maxLength={4000}
          value={notes}
          onChange={(event) => {
            setNotes(event.target.value);
            setSaved(false);
          }}
        />
        <ErrorNotice error={action.error} />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" busy={action.pending} busyLabel="Saving…">
            Save marks
          </Button>
          {saved ? (
            <span role="status" className="text-sm text-success-fg">
              Saved.
            </span>
          ) : null}
        </div>
      </div>
    </form>
  );
}
