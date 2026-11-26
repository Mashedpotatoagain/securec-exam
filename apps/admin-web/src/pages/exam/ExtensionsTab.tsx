import { useMemo, useState, type FormEvent } from 'react';
import { Button } from '../../components/Button';
import { EmptyState, ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { SelectField, TextArea, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { StudentPicker, useRoster } from '../../components/StudentPicker';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { can } from '../../lib/capabilities';
import { formatDateTime, humanise, parseInteger } from '../../lib/format';
import { backend } from '../../services/api';
import type { RosterStudent } from '../../types/api';
import { useExam } from './ExamLayout';

export function ExtensionsTab() {
  const { exam } = useExam();
  const manage = can(exam.capabilities, 'MANAGE_EXAM');
  const monitor = can(exam.capabilities, 'MONITOR');
  const finished = exam.status === 'ENDED' || exam.status === 'CANCELLED';
  const roster = useRoster(exam.id);
  const students = roster.data ?? [];

  return (
    <div className="space-y-4">
      <ErrorNotice error={roster.error} onRetry={roster.reload} />
      <ExtensionsSection students={students} editable={manage && !finished} />
      {monitor ? <WaiversSection students={students} editable={manage && !finished} /> : null}
    </div>
  );
}

function ExtensionsSection({ students, editable }: { students: readonly RosterStudent[]; editable: boolean }) {
  const { exam } = useExam();
  const notify = useToast();
  const extensions = useResource((signal) => backend.listExtensions(exam.id, signal), [exam.id]);
  const action = useAction();
  const [userId, setUserId] = useState('');
  const [minutes, setMinutes] = useState('');
  const [reason, setReason] = useState('');
  const [touched, setTouched] = useState(false);

  const minutesValue = parseInteger(minutes);
  const problems = {
    student: userId ? '' : 'Choose a student.',
    minutes: minutesValue !== null && minutesValue >= 1 && minutesValue <= 600 ? '' : 'Enter 1 to 600 minutes.',
    reason: reason.trim().length >= 3 ? '' : 'Enter a reason of at least 3 characters.',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid || minutesValue === null) return;
    const done = await action.run(() => backend.grantExtension(exam.id, { user_id: userId, minutes: minutesValue, reason: reason.trim() }));
    if (done) {
      notify(
        done.sessions_updated > 0
          ? `Additional time granted. The student's deadline has moved.`
          : 'Additional time granted. It applies when the student starts.',
      );
      setUserId('');
      setMinutes('');
      setReason('');
      setTouched(false);
      extensions.reload();
    }
  }

  return (
    <Section title="Additional time" description="Extra minutes for one student, on top of the examination duration and any extra time set in the roster. Several grants add up.">
      {editable ? (
        <form onSubmit={submit} noValidate className="mb-4 space-y-3 rounded-md border border-line p-3">
          <h3 className="text-sm font-semibold">Grant additional time</h3>
          <StudentPicker students={students} value={userId} onChange={setUserId} required error={touched ? problems.student || undefined : undefined} />
          <div className="grid gap-3 sm:grid-cols-[12rem_1fr]">
            <TextField
              label="Additional minutes"
              required
              inputMode="numeric"
              value={minutes}
              onChange={(event) => setMinutes(event.target.value)}
              error={touched ? problems.minutes || undefined : undefined}
            />
            <TextArea
              label="Reason"
              required
              rows={2}
              maxLength={500}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              hint="For example an approved accommodation or time lost to a technical fault. Recorded in the audit log."
              error={touched ? problems.reason || undefined : undefined}
            />
          </div>
          <ErrorNotice error={action.error} />
          <Button type="submit" variant="primary" busy={action.pending} busyLabel="Granting…">
            Grant additional time
          </Button>
        </form>
      ) : null}

      <ResourceView resource={extensions} label="Loading extensions…">
        {(list) =>
          list.length === 0 ? (
            <EmptyState title="No additional time has been granted" />
          ) : (
            <DataTable caption="Additional-time allowances">
              <thead>
                <tr>
                  <Th>Granted</Th>
                  <Th>Roll number</Th>
                  <Th>Name</Th>
                  <Th>Minutes</Th>
                  <Th>Reason</Th>
                </tr>
              </thead>
              <tbody>
                {list.map((extension) => (
                  <tr key={extension.id}>
                    <Td className="tabular whitespace-nowrap">{formatDateTime(extension.created_at)}</Td>
                    <Td className="font-medium">{extension.roll_number || '—'}</Td>
                    <Td>{extension.name}</Td>
                    <Td className="tabular">{extension.minutes}</Td>
                    <Td>{extension.reason}</Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )
        }
      </ResourceView>
    </Section>
  );
}

function WaiversSection({ students, editable }: { students: readonly RosterStudent[]; editable: boolean }) {
  const { exam } = useExam();
  const notify = useToast();
  const waivers = useResource((signal) => backend.listWaivers(exam.id, signal), [exam.id]);
  const policy = useResource((signal) => backend.getPolicy(exam.id, signal), [exam.id], editable);
  const action = useAction();
  const [userId, setUserId] = useState('');
  const [checkKey, setCheckKey] = useState('');
  const [reason, setReason] = useState('');
  const [touched, setTouched] = useState(false);
  const byId = useMemo(() => new Map(students.map((student) => [student.user_id, student])), [students]);

  const problems = {
    student: userId ? '' : 'Choose a student.',
    check: checkKey ? '' : 'Choose a check.',
    reason: reason.trim().length >= 3 ? '' : 'Enter a reason of at least 3 characters.',
  };
  const invalid = Object.values(problems).some(Boolean);
  const mandatory = policy.data?.policy.mandatory_checks ?? [];

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid) return;
    const done = await action.run(() => backend.grantWaiver(exam.id, { user_id: userId, check_key: checkKey, reason: reason.trim() }));
    if (done) {
      notify('Waiver granted. The student should run the checks again.');
      setUserId('');
      setCheckKey('');
      setReason('');
      setTouched(false);
      waivers.reload();
    }
  }

  return (
    <Section
      title="Preflight waivers"
      description="A waiver lets one student pass one pre-examination check that their device cannot satisfy. It never relaxes the policy for anyone else."
    >
      {editable ? (
        <form onSubmit={submit} noValidate className="mb-4 space-y-3 rounded-md border border-line p-3">
          <h3 className="text-sm font-semibold">Grant a waiver</h3>
          <Notice tone="warning" title="A waiver removes a safeguard for this student">
            Grant one only for a documented reason, such as an approved accessibility need or a device the institution has inspected.
          </Notice>
          <StudentPicker students={students} value={userId} onChange={setUserId} required error={touched ? problems.student || undefined : undefined} />
          <ErrorNotice error={policy.error} onRetry={policy.reload} />
          <div className="grid gap-3 sm:grid-cols-[16rem_1fr]">
            <SelectField
              label="Check to waive"
              required
              value={checkKey}
              onChange={(event) => setCheckKey(event.target.value)}
              placeholder={policy.loading ? 'Loading checks…' : 'Choose a check'}
              options={(policy.data?.client_checks ?? []).map((key) => ({
                value: key,
                label: `${humanise(key)}${mandatory.includes(key) ? '' : ' (not mandatory)'}`,
              }))}
              hint="Only checks performed by the student application can be waived."
              error={touched ? problems.check || undefined : undefined}
            />
            <TextArea
              label="Reason"
              required
              rows={2}
              maxLength={500}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              hint="Recorded in the audit log."
              error={touched ? problems.reason || undefined : undefined}
            />
          </div>
          <ErrorNotice error={action.error} />
          <Button type="submit" variant="primary" busy={action.pending} busyLabel="Granting…">
            Grant waiver
          </Button>
        </form>
      ) : null}

      <ResourceView resource={waivers} label="Loading waivers…">
        {(list) =>
          list.length === 0 ? (
            <EmptyState title="No waivers have been granted" />
          ) : (
            <DataTable caption="Preflight waivers">
              <thead>
                <tr>
                  <Th>Granted</Th>
                  <Th>Student</Th>
                  <Th>Check</Th>
                  <Th>Reason</Th>
                </tr>
              </thead>
              <tbody>
                {list.map((waiver) => {
                  const student = byId.get(waiver.user_id);
                  return (
                    <tr key={waiver.id}>
                      <Td className="tabular whitespace-nowrap">{formatDateTime(waiver.created_at)}</Td>
                      <Td>
                        {waiver.name
                          ? `${waiver.roll_number ? `${waiver.roll_number} · ` : ''}${waiver.name}`
                          : student
                            ? `${student.roll_number} · ${student.name}`
                            : 'Unknown student'}
                      </Td>
                      <Td className="font-medium">{humanise(waiver.check_key)}</Td>
                      <Td>{waiver.reason}</Td>
                    </tr>
                  );
                })}
              </tbody>
            </DataTable>
          )
        }
      </ResourceView>
    </Section>
  );
}
