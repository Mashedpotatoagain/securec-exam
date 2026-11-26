import { useMemo, useRef, useState } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal } from '../../components/Dialog';
import { EmptyState, ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { RosterPreview } from '../../components/RosterPreview';
import { useRoster } from '../../components/StudentPicker';
import { DataTable, Pagination, SortableTh, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { can, canAny } from '../../lib/capabilities';
import { buildCredentialsCsv, credentialsFileName } from '../../lib/csv';
import { saveText } from '../../lib/download';
import { matchesQuery, nextSort, paginate, sortRows, type SortSpec } from '../../lib/table';
import { backend } from '../../services/api';
import type { IssuedCredential, RosterPreview as RosterPreviewData, RosterStudent } from '../../types/api';
import { useExam } from './ExamLayout';

type RosterSortKey = 'roll_number' | 'name' | 'email' | 'group' | 'section';
const MAX_FILE_BYTES = 5 * 1024 * 1024;

type CredentialRequest = { kind: 'missing' } | { kind: 'all' } | { kind: 'one'; student: RosterStudent };

export function RosterTab() {
  const { exam, reload: reloadExam } = useExam();
  const notify = useToast();
  const manage = can(exam.capabilities, 'MANAGE_EXAM');
  const mayReissue = canAny(exam.capabilities, 'MANAGE_EXAM', 'AUTHORIZE_RECOVERY');
  const finished = exam.status === 'ENDED' || exam.status === 'CANCELLED';
  const roster = useRoster(exam.id);

  const [query, setQuery] = useState('');
  const [group, setGroup] = useState('');
  const [sort, setSort] = useState<SortSpec<RosterSortKey>>({ key: 'roll_number', direction: 'asc' });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [removing, setRemoving] = useState<RosterStudent | null>(null);
  const [credentialRequest, setCredentialRequest] = useState<CredentialRequest | null>(null);
  const [issued, setIssued] = useState<IssuedCredential[] | null>(null);

  const groups = useMemo(() => [...new Set((roster.data ?? []).map((student) => student.group).filter(Boolean))].sort(), [roster.data]);
  const filtered = useMemo(() => {
    const rows = (roster.data ?? []).filter(
      (student) => matchesQuery(query, student.name, student.roll_number, student.email) && (!group || student.group === group),
    );
    return sortRows(rows, (student) => student[sort.key], sort.direction);
  }, [roster.data, query, group, sort]);
  const slice = paginate(filtered, page, pageSize);
  const withoutCredential = (roster.data ?? []).filter((student) => !student.has_credential).length;

  function refresh() {
    roster.reload();
    reloadExam();
  }

  async function issueCredentials(request: CredentialRequest) {
    const body =
      request.kind === 'one' ? { user_ids: [request.student.user_id] } : request.kind === 'all' ? { regenerate: true } : { regenerate: false };
    const credentials = await backend.issueCredentials(exam.id, body);
    roster.reload();
    if (credentials.length === 0) {
      notify('Every student already has a credential. Nothing was issued.', 'info');
      return;
    }
    setIssued(credentials);
  }

  const header = (key: RosterSortKey, label: string) => (
    <SortableTh sortKey={key} sort={sort} onSort={(next) => setSort(nextSort(sort, next))}>
      {label}
    </SortableTh>
  );

  return (
    <div className="space-y-4">
      {manage && !finished ? <UploadSection examId={exam.id} onImported={refresh} /> : null}

      <Section
        title="Students"
        description={`${roster.data?.length ?? exam.candidate_count} on the roster${manage ? `, ${withoutCredential} without a credential` : ''}.`}
        actions={
          manage && !finished ? (
            <>
              <Button size="sm" onClick={() => setCredentialRequest({ kind: 'missing' })} disabled={(roster.data?.length ?? 0) === 0}>
                Issue missing credentials
              </Button>
              <Button size="sm" onClick={() => setCredentialRequest({ kind: 'all' })} disabled={(roster.data?.length ?? 0) === 0}>
                Regenerate all credentials
              </Button>
            </>
          ) : undefined
        }
      >
        <div className="mb-3 flex flex-wrap items-end gap-3">
          <TextField
            label="Search students"
            type="search"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            placeholder="Name, roll number or email"
            className="w-64 max-w-full"
          />
          <SelectField
            label="Group"
            value={group}
            onChange={(event) => {
              setGroup(event.target.value);
              setPage(1);
            }}
            placeholder="Every group"
            options={groups.map((name) => ({ value: name, label: name }))}
            className="w-44"
          />
        </div>

        <ResourceView resource={roster} label="Loading the roster…">
          {(students) =>
            students.length === 0 ? (
              <EmptyState title="No students on the roster">{manage ? 'Upload a CSV or XLSX file above to add students.' : null}</EmptyState>
            ) : (
              <>
                <DataTable caption="Students registered for this examination">
                  <thead>
                    <tr>
                      {header('roll_number', 'Roll number')}
                      {header('name', 'Name')}
                      {header('email', 'Email')}
                      {header('group', 'Group')}
                      {header('section', 'Section')}
                      <Th>Set</Th>
                      <Th>Extra time</Th>
                      <Th>Credential</Th>
                      {manage || mayReissue ? <Th>Actions</Th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {slice.items.length === 0 ? (
                      <tr>
                        <Td colSpan={9} className="text-ink-muted">
                          No students match these filters.
                        </Td>
                      </tr>
                    ) : (
                      slice.items.map((student) => {
                        const extra = Number(student.accommodations?.extra_time_minutes ?? 0);
                        return (
                          <tr key={student.user_id} className="hover:bg-raised">
                            <Td className="font-medium whitespace-nowrap">{student.roll_number || '—'}</Td>
                            <Td>{student.name}</Td>
                            <Td>{student.email}</Td>
                            <Td>{student.group || '—'}</Td>
                            <Td>{student.section || '—'}</Td>
                            <Td>{student.assigned_set || '—'}</Td>
                            <Td className="tabular">{extra > 0 ? `${extra} min` : '—'}</Td>
                            <Td>
                              {student.credential_used ? (
                                <Badge tone="success">Used</Badge>
                              ) : student.has_credential ? (
                                <Badge tone="info">Issued</Badge>
                              ) : (
                                <Badge tone="neutral">Not issued</Badge>
                              )}
                            </Td>
                            {manage || mayReissue ? (
                              <Td className="whitespace-nowrap">
                                {mayReissue && !finished ? (
                                  <Button
                                    size="sm"
                                    variant="quiet"
                                    onClick={() => setCredentialRequest({ kind: 'one', student })}
                                    aria-label={`Issue a new credential to ${student.name}`}
                                  >
                                    New credential
                                  </Button>
                                ) : null}
                                {manage ? (
                                  <Button size="sm" variant="quiet" onClick={() => setRemoving(student)} aria-label={`Remove ${student.name} from the roster`}>
                                    Remove
                                  </Button>
                                ) : null}
                              </Td>
                            ) : null}
                          </tr>
                        );
                      })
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
            )
          }
        </ResourceView>
      </Section>

      {removing ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setRemoving(null))}
          title={`Remove ${removing.name} from the roster?`}
          description="Only a student who has not joined the examination can be removed. Their account is kept."
          confirmLabel="Remove student"
          variant="danger"
          onConfirm={async () => {
            await backend.removeFromRoster(exam.id, removing.user_id);
            notify(`${removing.name} was removed from the roster.`);
            refresh();
          }}
        />
      ) : null}

      {credentialRequest ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setCredentialRequest(null))}
          title={
            credentialRequest.kind === 'one'
              ? `Issue a new credential to ${credentialRequest.student.name}?`
              : credentialRequest.kind === 'all'
                ? 'Regenerate every credential?'
                : 'Issue credentials to students without one?'
          }
          description={
            credentialRequest.kind === 'one'
              ? 'Any earlier credential for this student stops working and the device it was used on is released. Use this to authorise a change of device.'
              : credentialRequest.kind === 'all'
                ? 'Every credential issued so far stops working, including those already handed out. All students will need the new ones.'
                : 'Students who already have a credential keep it.'
          }
          confirmLabel={credentialRequest.kind === 'all' ? 'Regenerate all' : 'Issue'}
          variant={credentialRequest.kind === 'all' ? 'danger' : 'primary'}
          onConfirm={() => issueCredentials(credentialRequest)}
        >
          <Notice tone="warning" title="Credentials are shown once">
            You will see the new credentials on the next screen only. Download or copy them there: they cannot be shown again.
          </Notice>
        </ConfirmDialog>
      ) : null}

      {issued ? <IssuedCredentialsDialog examName={exam.name} credentials={issued} onClose={() => setIssued(null)} /> : null}
    </div>
  );
}

function UploadSection({ examId, onImported }: { examId: string; onImported: () => void }) {
  const notify = useToast();
  const input = useRef<HTMLInputElement>(null);
  const check = useAction();
  const importing = useAction();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<RosterPreviewData | null>(null);
  const [localProblem, setLocalProblem] = useState('');

  function reset() {
    setFile(null);
    setPreview(null);
    setLocalProblem('');
    check.reset();
    importing.reset();
    if (input.current) input.current.value = '';
  }

  async function choose(chosen: File | null) {
    setPreview(null);
    setLocalProblem('');
    importing.reset();
    setFile(chosen);
    if (!chosen) return;
    if (!/\.(csv|xlsx)$/i.test(chosen.name)) {
      setLocalProblem('Choose a .csv or .xlsx file.');
      return;
    }
    if (chosen.size > MAX_FILE_BYTES) {
      setLocalProblem('The file is larger than 5 MB.');
      return;
    }
    const result = await check.run(() => backend.previewRoster(examId, chosen));
    if (result) setPreview(result);
  }

  async function runImport() {
    if (!file || !preview?.can_import) return;
    const result = await importing.run(() => backend.importRoster(examId, file));
    if (result) {
      const { candidates_added: added, candidates_updated: updated } = result.imported;
      notify(`Roster imported: ${added} added, ${updated} updated.`);
      reset();
      onImported();
    }
  }

  return (
    <Section
      title="Import a roster"
      description="Upload a CSV or XLSX file with the columns roll_number, name and email. Optional columns: group, section, department, semester, registration_number, extra_time_minutes."
    >
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="roster-file" className="mb-1 block text-sm font-medium text-ink">
            Roster file
          </label>
          <input
            id="roster-file"
            ref={input}
            type="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="block max-w-full text-sm text-ink file:mr-3 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-ink"
            aria-describedby="roster-file-hint"
            onChange={(event) => void choose(event.target.files?.[0] ?? null)}
          />
          <p id="roster-file-hint" className="mt-1 text-xs text-ink-muted">
            The file is checked first. Nothing is saved until you choose to import it.
          </p>
        </div>
        {check.pending ? (
          <p role="status" className="text-sm text-ink-muted">
            Checking the file…
          </p>
        ) : null}
      </div>
      {localProblem ? <Notice tone="danger" role="alert" title={localProblem} className="mt-3" /> : null}
      <ErrorNotice error={check.error} className="mt-3" />
      <ErrorNotice error={importing.error} className="mt-3" />
      {preview && file ? (
        <div className="mt-4 border-t border-line pt-4">
          <h3 className="mb-2 text-sm font-semibold text-ink">Preview</h3>
          <RosterPreview preview={preview} fileName={file.name} onImport={() => void runImport()} onDiscard={reset} importing={importing.pending} />
        </div>
      ) : null}
    </Section>
  );
}

function IssuedCredentialsDialog({ examName, credentials, onClose }: { examName: string; credentials: IssuedCredential[]; onClose: () => void }) {
  const [downloaded, setDownloaded] = useState(false);

  function download() {
    saveText(buildCredentialsCsv(credentials), credentialsFileName(examName));
    setDownloaded(true);
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={`${credentials.length} ${credentials.length === 1 ? 'credential' : 'credentials'} issued`}
      description="Give each student their own credential in person. They type it together with their roll number or email."
      size="lg"
      footer={
        <>
          <Button variant="primary" onClick={download}>
            Download as CSV
          </Button>
          <Button onClick={onClose}>{downloaded ? 'Close' : 'Close without downloading'}</Button>
        </>
      }
    >
      <Notice tone="warning" role="alert" title="These credentials cannot be shown again">
        Only a hash is stored on the server. Download the list or copy the values now. If one is lost, issue a new credential for that student. Keep the
        file private and delete it after the examination.
      </Notice>
      {downloaded ? (
        <p role="status" className="mt-2 text-sm text-success-fg">
          The CSV file was saved by your browser.
        </p>
      ) : null}
      <DataTable caption="Issued credentials" className="mt-3 max-h-80 overflow-y-auto">
        <thead>
          <tr>
            <Th>Roll number</Th>
            <Th>Name</Th>
            <Th>Email</Th>
            <Th>Credential</Th>
          </tr>
        </thead>
        <tbody>
          {credentials.map((row) => (
            <tr key={`${row.roll_number}:${row.email}`}>
              <Td className="font-medium">{row.roll_number || '—'}</Td>
              <Td>{row.name}</Td>
              <Td>{row.email}</Td>
              <Td className="font-mono select-all">{row.credential}</Td>
            </tr>
          ))}
        </tbody>
      </DataTable>
    </Modal>
  );
}
