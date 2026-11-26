import { useId, useState, type FormEvent } from 'react';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal, type ReasonRequirement } from '../../components/Dialog';
import { ErrorNotice, Notice } from '../../components/Feedback';
import { Checkbox, SelectField, TextField } from '../../components/Form';
import { DescriptionList, Section } from '../../components/Layout';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { can, lifecycleActions, type LifecycleAction } from '../../lib/capabilities';
import { formatDateTime, formatDuration, fromDateTimeLocal, humanise, parseInteger, toDateTimeLocal } from '../../lib/format';
import { questionModeLabel } from '../../lib/labels';
import { backend } from '../../services/api';
import { COMPILER_STANDARDS, QUESTION_MODES, type CompilerStandard, type ExamDetail, type ExamPatchInput, type QuestionMode } from '../../types/api';
import { useExam } from './ExamLayout';

interface LifecycleCopy {
  button: string;
  title: string;
  description: string;
  confirm: string;
  danger?: boolean;
  reason?: ReasonRequirement;
  done: string;
}

const LIFECYCLE: Record<LifecycleAction, LifecycleCopy> = {
  publish: {
    button: 'Publish',
    title: 'Publish this examination?',
    description: 'Students on the roster can sign in, run the pre-examination checks and wait in the waiting room. The clock does not start yet.',
    confirm: 'Publish examination',
    done: 'The examination is published.',
  },
  start: {
    button: 'Start',
    title: 'Start the examination now?',
    description: 'The clock starts for everyone. Students in the waiting room receive their questions immediately. Question assignment and compiler settings can no longer change.',
    confirm: 'Start examination',
    done: 'The examination has started.',
  },
  pause: {
    button: 'Pause',
    title: 'Pause the examination?',
    description: 'The clock stops for every student and editing is blocked until you resume. The paused time is added back to every deadline.',
    confirm: 'Pause examination',
    reason: { label: 'Reason', required: false, hint: 'Optional. Recorded in the audit log.' },
    done: 'The examination is paused.',
  },
  resume: {
    button: 'Resume',
    title: 'Resume the examination?',
    description: 'The clock restarts and deadlines move by the length of the pause.',
    confirm: 'Resume examination',
    done: 'The examination has resumed.',
  },
  end: {
    button: 'End',
    title: 'End the examination for everyone?',
    description: 'Every student still writing is submitted with their latest saved work. Students who never started are marked as expired. This cannot be undone.',
    confirm: 'End examination',
    danger: true,
    reason: { label: 'Reason', required: false, hint: 'Optional. Shown on the submissions it creates.' },
    done: 'The examination has ended.',
  },
  cancel: {
    button: 'Cancel examination',
    title: 'Cancel this examination?',
    description: 'Every open session is cancelled without a submission. Use this only when the examination must be abandoned. This cannot be undone.',
    confirm: 'Cancel examination',
    danger: true,
    reason: { label: 'Reason for cancelling', required: true, minLength: 3, hint: 'Required. Recorded in the audit log and on every session.' },
    done: 'The examination has been cancelled.',
  },
};

export function SetupTab() {
  const { exam, reload } = useExam();
  const notify = useToast();
  const manage = can(exam.capabilities, 'MANAGE_EXAM');
  const [editing, setEditing] = useState(false);
  const [pendingAction, setPendingAction] = useState<LifecycleAction | null>(null);
  const [regenerating, setRegenerating] = useState(false);
  const actions = lifecycleActions(exam.capabilities, exam.status);
  const finished = exam.status === 'ENDED' || exam.status === 'CANCELLED';

  async function runLifecycle(action: LifecycleAction, reason: string) {
    switch (action) {
      case 'publish':
        await backend.publishExam(exam.id);
        break;
      case 'start':
        await backend.startExam(exam.id);
        break;
      case 'pause':
        await backend.pauseExam(exam.id, reason);
        break;
      case 'resume':
        await backend.resumeExam(exam.id);
        break;
      case 'end':
        await backend.endExam(exam.id, reason);
        break;
      case 'cancel':
        await backend.cancelExam(exam.id, reason);
        break;
    }
    notify(LIFECYCLE[action].done);
    reload();
  }

  const copy = pendingAction ? LIFECYCLE[pendingAction] : null;

  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Section
        title="Details"
        className="xl:col-span-2"
        actions={
          manage && !finished ? (
            <Button size="sm" onClick={() => setEditing(true)}>
              Edit details
            </Button>
          ) : undefined
        }
      >
        <DescriptionList
          columns={3}
          items={[
            { label: 'Course', value: exam.course ? `${exam.course.code} · ${exam.course.name}` : '—' },
            { label: 'Semester', value: exam.semester || '—' },
            { label: 'Duration', value: formatDuration(exam.duration_minutes * 60) },
            { label: 'Scheduled start', value: formatDateTime(exam.scheduled_start) },
            { label: 'Scheduled end', value: formatDateTime(exam.scheduled_end) },
            { label: 'Late entry', value: exam.late_entry_minutes === null ? 'No cut-off' : `Until ${exam.late_entry_minutes} min after the start` },
            { label: 'Actual start', value: formatDateTime(exam.actual_start_at) },
            { label: 'Actual end', value: formatDateTime(exam.actual_end_at) },
            { label: 'Time paused', value: formatDuration(exam.total_paused_seconds) },
            { label: 'Compiler standard', value: exam.compiler_standard.toUpperCase() },
            { label: 'Question mode', value: questionModeLabel(exam.question_mode) },
            { label: 'Shuffle questions', value: exam.shuffle_questions ? 'Yes' : 'No' },
            ...(exam.question_mode === 'RANDOM_POOL'
              ? [{ label: 'Questions drawn per student', value: exam.pool_draw_count ?? 'All pool questions' }]
              : []),
            { label: 'Maximum marks', value: exam.max_marks },
            { label: 'Mock examination', value: exam.is_mock ? 'Yes' : 'No' },
            { label: 'Minimum client version', value: exam.min_client_version || 'Server default' },
            { label: 'Policy preset', value: exam.policy?.preset ? humanise(exam.policy.preset) : '—' },
          ]}
        />
      </Section>

      <div className="min-w-0 space-y-4">
        {exam.access_code !== undefined ? (
          <Section
            title="Access code"
            description="Students type this code to join. Share it in the room, not in advance."
            actions={
              manage && !finished ? (
                <Button size="sm" onClick={() => setRegenerating(true)}>
                  Regenerate
                </Button>
              ) : undefined
            }
          >
            <p className="font-mono text-2xl font-semibold tracking-[0.3em] text-ink" data-testid="access-code">
              {exam.access_code || '—'}
            </p>
            <p className="mt-1 text-xs text-ink-muted">
              {exam.access_code_expires_at ? `Expires ${formatDateTime(exam.access_code_expires_at)}.` : 'Does not expire.'}
            </p>
          </Section>
        ) : null}

        {manage ? (
          <Section title="Lifecycle" description="Each step asks for confirmation.">
            {actions.length === 0 ? (
              <p className="text-sm text-ink-muted">This examination is finished. No further steps are available.</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {actions.map((action) => (
                  <Button
                    key={action}
                    variant={LIFECYCLE[action].danger ? 'danger' : action === 'cancel' ? 'secondary' : 'primary'}
                    onClick={() => setPendingAction(action)}
                  >
                    {LIFECYCLE[action].button}
                  </Button>
                ))}
              </div>
            )}
            {exam.status === 'DRAFT' && exam.question_count === 0 ? (
              <Notice tone="info" title="Add at least one question before publishing" className="mt-3" />
            ) : null}
            {exam.status === 'DRAFT' && exam.candidate_count === 0 ? (
              <Notice tone="info" title="The roster is empty" className="mt-3">
                Import students on the Roster tab so they can join.
              </Notice>
            ) : null}
          </Section>
        ) : null}
      </div>

      {copy && pendingAction ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setPendingAction(null))}
          title={copy.title}
          description={copy.description}
          confirmLabel={copy.confirm}
          variant={copy.danger ? 'danger' : 'primary'}
          reason={copy.reason}
          onConfirm={(reason) => runLifecycle(pendingAction, reason)}
        />
      ) : null}

      {regenerating ? <RegenerateDialog exam={exam} onClose={() => setRegenerating(false)} onDone={reload} /> : null}
      {editing ? <EditDetailsDialog exam={exam} onClose={() => setEditing(false)} onSaved={reload} /> : null}
    </div>
  );
}

function RegenerateDialog({ exam, onClose, onDone }: { exam: ExamDetail; onClose: () => void; onDone: () => void }) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const [ttl, setTtl] = useState('');
  const ttlValue = ttl.trim() === '' ? null : parseInteger(ttl);
  const problem = ttl.trim() !== '' && (ttlValue === null || ttlValue < 1 || ttlValue > 1440) ? 'Enter 1 to 1440 minutes, or leave empty.' : '';

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (problem) return;
    const result = await action.run(() => backend.regenerateAccessCode(exam.id, ttlValue));
    if (result) {
      notify('A new access code has been generated. The old code no longer works.');
      onDone();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title="Generate a new access code?"
      description="The current code stops working immediately. Students who have already joined are not affected."
      size="sm"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending}>
            Generate new code
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <TextField
          label="Expires after (minutes)"
          inputMode="numeric"
          value={ttl}
          onChange={(event) => setTtl(event.target.value)}
          hint="Leave empty for a code that does not expire."
          error={problem || undefined}
        />
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}

function EditDetailsDialog({ exam, onClose, onSaved }: { exam: ExamDetail; onClose: () => void; onSaved: () => void }) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const started = exam.status !== 'DRAFT' && exam.status !== 'PUBLISHED';
  const [name, setName] = useState(exam.name);
  const [semester, setSemester] = useState(exam.semester ?? '');
  const [duration, setDuration] = useState(String(exam.duration_minutes));
  const [start, setStart] = useState(toDateTimeLocal(exam.scheduled_start));
  const [end, setEnd] = useState(toDateTimeLocal(exam.scheduled_end));
  const [standard, setStandard] = useState<CompilerStandard>(exam.compiler_standard);
  const [mode, setMode] = useState<QuestionMode>(exam.question_mode);
  const [poolDraw, setPoolDraw] = useState(exam.pool_draw_count === null ? '' : String(exam.pool_draw_count));
  const [shuffle, setShuffle] = useState(exam.shuffle_questions);
  const [mock, setMock] = useState(exam.is_mock);
  const [lateEntry, setLateEntry] = useState(exam.late_entry_minutes === null ? '' : String(exam.late_entry_minutes));
  const [maxMarks, setMaxMarks] = useState(String(exam.max_marks));
  const [minVersion, setMinVersion] = useState(exam.min_client_version ?? '');
  const [touched, setTouched] = useState(false);

  const durationValue = parseInteger(duration);
  const lateEntryValue = lateEntry.trim() === '' ? null : parseInteger(lateEntry);
  const poolDrawValue = poolDraw.trim() === '' ? null : parseInteger(poolDraw);
  const maxMarksValue = parseInteger(maxMarks);
  const problems = {
    name: name.trim() ? '' : 'Enter a name.',
    duration: durationValue !== null && durationValue >= 1 && durationValue <= 720 ? '' : 'Enter 1 to 720 minutes.',
    lateEntry: lateEntry.trim() === '' || (lateEntryValue !== null && lateEntryValue >= 0 && lateEntryValue <= 720) ? '' : 'Enter 0 to 720, or leave empty.',
    poolDraw: poolDraw.trim() === '' || (poolDrawValue !== null && poolDrawValue >= 1 && poolDrawValue <= 100) ? '' : 'Enter 1 to 100, or leave empty.',
    maxMarks: maxMarksValue !== null && maxMarksValue >= 0 && maxMarksValue <= 10000 ? '' : 'Enter 0 to 10000.',
    minVersion: minVersion.trim() === '' || /^\d+(\.\d+){0,3}$/.test(minVersion.trim()) ? '' : 'Use a version such as 1.2.0, or leave empty.',
    schedule: start && end && new Date(end) <= new Date(start) ? 'The end must be after the start.' : '',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid || durationValue === null || maxMarksValue === null) return;
    const changes: ExamPatchInput = {
      name: name.trim(),
      semester: semester.trim() || null,
      duration_minutes: durationValue,
      scheduled_start: fromDateTimeLocal(start),
      scheduled_end: fromDateTimeLocal(end),
      is_mock: mock,
      late_entry_minutes: lateEntryValue,
      max_marks: maxMarksValue,
      min_client_version: minVersion.trim() || null,
    };
    // The server refuses changes to these once the examination has started, so only send them before.
    if (!started) {
      changes.compiler_standard = standard;
      changes.question_mode = mode;
      changes.shuffle_questions = shuffle;
      changes.pool_draw_count = mode === 'RANDOM_POOL' ? poolDrawValue : null;
    }
    const saved = await action.run(() => backend.updateExam(exam.id, changes));
    if (saved) {
      notify('Examination details saved.');
      onSaved();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title="Edit examination details"
      size="lg"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Saving…">
            Save details
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="grid gap-3 sm:grid-cols-2">
        {started ? (
          <Notice tone="info" title="The examination has started" className="sm:col-span-2">
            The compiler standard, question mode and shuffling can no longer change. Changing the duration moves every student's deadline.
          </Notice>
        ) : null}
        <TextField label="Name" required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} error={touched ? problems.name : undefined} />
        <TextField label="Semester" maxLength={60} value={semester} onChange={(event) => setSemester(event.target.value)} />
        <TextField
          label="Duration in minutes"
          required
          inputMode="numeric"
          value={duration}
          onChange={(event) => setDuration(event.target.value)}
          error={touched ? problems.duration : undefined}
        />
        <TextField
          label="Maximum marks"
          inputMode="numeric"
          value={maxMarks}
          onChange={(event) => setMaxMarks(event.target.value)}
          error={touched ? problems.maxMarks : undefined}
        />
        <TextField label="Scheduled start" type="datetime-local" value={start} onChange={(event) => setStart(event.target.value)} hint="Your local time." />
        <TextField label="Scheduled end" type="datetime-local" value={end} onChange={(event) => setEnd(event.target.value)} error={problems.schedule || undefined} />
        <SelectField
          label="Compiler standard"
          value={standard}
          disabled={started}
          onChange={(event) => setStandard(event.target.value as CompilerStandard)}
          options={COMPILER_STANDARDS.map((value) => ({ value, label: value.toUpperCase() }))}
        />
        <SelectField
          label="Question mode"
          value={mode}
          disabled={started}
          onChange={(event) => setMode(event.target.value as QuestionMode)}
          options={QUESTION_MODES.map((value) => ({ value, label: questionModeLabel(value) }))}
        />
        {mode === 'RANDOM_POOL' ? (
          <TextField
            label="Questions drawn per student"
            inputMode="numeric"
            value={poolDraw}
            disabled={started}
            onChange={(event) => setPoolDraw(event.target.value)}
            error={touched ? problems.poolDraw : undefined}
            hint="Leave empty to give every pool question."
          />
        ) : null}
        <TextField
          label="Late entry allowed for (minutes)"
          inputMode="numeric"
          value={lateEntry}
          onChange={(event) => setLateEntry(event.target.value)}
          error={touched ? problems.lateEntry : undefined}
          hint="Leave empty for no cut-off."
        />
        <TextField
          label="Minimum client version"
          value={minVersion}
          onChange={(event) => setMinVersion(event.target.value)}
          error={touched ? problems.minVersion : undefined}
          hint="Leave empty to use the server default."
        />
        <Checkbox label="Shuffle the order of questions for each student" checked={shuffle} disabled={started} onChange={(event) => setShuffle(event.target.checked)} />
        <Checkbox label="Mock examination" checked={mock} onChange={(event) => setMock(event.target.checked)} />
        <ErrorNotice error={action.error} className="sm:col-span-2" />
      </form>
    </Modal>
  );
}
