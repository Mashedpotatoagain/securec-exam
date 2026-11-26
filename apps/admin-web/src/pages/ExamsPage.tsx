import { useId, useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { StatusBadge, Badge } from '../components/Badge';
import { Button } from '../components/Button';
import { Modal } from '../components/Dialog';
import { EmptyState, ErrorNotice, ResourceView } from '../components/Feedback';
import { Checkbox, SelectField, TextField } from '../components/Form';
import { PageHeader } from '../components/Layout';
import { DataTable, SortableTh, Td, Th } from '../components/Table';
import { useAction } from '../hooks/useAction';
import { useDocumentTitle } from '../hooks/useNow';
import { useResource } from '../hooks/useResource';
import { canCreateExams } from '../lib/capabilities';
import { formatDateTime, formatDuration, fromDateTimeLocal, parseInteger } from '../lib/format';
import { describeExamStatus, questionModeLabel } from '../lib/labels';
import { matchesQuery, nextSort, sortRows, type SortSpec } from '../lib/table';
import { backend } from '../services/api';
import { useAuth } from '../services/auth';
import { COMPILER_STANDARDS, QUESTION_MODES, type CompilerStandard, type Course, type Exam, type ExamCreateInput, type QuestionMode } from '../types/api';

type ExamSortKey = 'name' | 'course' | 'status' | 'scheduled_start' | 'duration_minutes';

const ACCESSORS: Record<ExamSortKey, (exam: Exam) => unknown> = {
  name: (exam) => exam.name,
  course: (exam) => exam.course?.code,
  status: (exam) => exam.status,
  scheduled_start: (exam) => exam.scheduled_start,
  duration_minutes: (exam) => exam.duration_minutes,
};

export function ExamsPage() {
  useDocumentTitle('Examinations');
  const { user } = useAuth();
  const exams = useResource((signal) => backend.listExams(signal), []);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const [sort, setSort] = useState<SortSpec<ExamSortKey>>({ key: 'scheduled_start', direction: 'desc' });
  const [creating, setCreating] = useState(false);
  const mayCreate = canCreateExams(user?.roles);

  const visible = useMemo(() => {
    const filtered = (exams.data ?? []).filter(
      (exam) => matchesQuery(query, exam.name, exam.course?.code, exam.course?.name) && (!status || exam.status === status),
    );
    return sortRows(filtered, ACCESSORS[sort.key], sort.direction);
  }, [exams.data, query, status, sort]);

  return (
    <div>
      <PageHeader
        title="Examinations"
        subtitle="Examinations you created, teach, invigilate or assist on."
        actions={
          mayCreate ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              Create examination
            </Button>
          ) : undefined
        }
      />

      <div className="mb-3 flex flex-wrap items-end gap-3">
        <TextField
          label="Search examinations"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Name or course"
          className="w-64 max-w-full"
        />
        <SelectField
          label="Status"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          placeholder="Any status"
          options={['DRAFT', 'PUBLISHED', 'ACTIVE', 'PAUSED', 'ENDED', 'CANCELLED'].map((value) => ({
            value,
            label: describeExamStatus(value).label,
          }))}
          className="w-44"
        />
      </div>

      <ResourceView resource={exams} label="Loading examinations…">
        {(all) =>
          all.length === 0 ? (
            <EmptyState title="No examinations yet">
              {mayCreate ? 'Create an examination to get started.' : 'You have not been assigned to an examination.'}
            </EmptyState>
          ) : visible.length === 0 ? (
            <EmptyState title="No examinations match these filters" />
          ) : (
            <DataTable caption="Examinations">
              <thead>
                <tr>
                  <SortableTh sortKey="name" sort={sort} onSort={(key) => setSort(nextSort(sort, key))}>
                    Examination
                  </SortableTh>
                  <SortableTh sortKey="course" sort={sort} onSort={(key) => setSort(nextSort(sort, key))}>
                    Course
                  </SortableTh>
                  <SortableTh sortKey="status" sort={sort} onSort={(key) => setSort(nextSort(sort, key))}>
                    Status
                  </SortableTh>
                  <SortableTh sortKey="scheduled_start" sort={sort} onSort={(key) => setSort(nextSort(sort, key))}>
                    Scheduled start
                  </SortableTh>
                  <SortableTh sortKey="duration_minutes" sort={sort} onSort={(key) => setSort(nextSort(sort, key))}>
                    Duration
                  </SortableTh>
                  <Th>Questions</Th>
                </tr>
              </thead>
              <tbody>
                {visible.map((exam) => (
                  <tr key={exam.id} className="hover:bg-raised">
                    <Td>
                      <Link to={`/exams/${exam.id}`} className="font-medium">
                        {exam.name}
                      </Link>
                      {exam.is_mock ? (
                        <span className="ml-2">
                          <Badge tone="info">Mock</Badge>
                        </span>
                      ) : null}
                    </Td>
                    <Td>{exam.course ? `${exam.course.code} · ${exam.course.name}` : '—'}</Td>
                    <Td>
                      <StatusBadge status={describeExamStatus(exam.status)} />
                    </Td>
                    <Td className="tabular whitespace-nowrap">{formatDateTime(exam.scheduled_start)}</Td>
                    <Td className="tabular whitespace-nowrap">{formatDuration(exam.duration_minutes * 60)}</Td>
                    <Td>{questionModeLabel(exam.question_mode)}</Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )
        }
      </ResourceView>

      {creating ? <CreateExamDialog onClose={() => setCreating(false)} /> : null}
    </div>
  );
}

function CreateExamDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const courses = useResource((signal) => backend.listCourses(signal), []);
  const action = useAction();
  const formId = useId();
  const [courseId, setCourseId] = useState('');
  const [name, setName] = useState('');
  const [duration, setDuration] = useState('120');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [standard, setStandard] = useState<CompilerStandard>('c17');
  const [mode, setMode] = useState<QuestionMode>('COMMON');
  const [poolDraw, setPoolDraw] = useState('');
  const [shuffle, setShuffle] = useState(false);
  const [mock, setMock] = useState(false);
  const [lateEntry, setLateEntry] = useState('');
  const [preset, setPreset] = useState<'MONITOR' | 'STANDARD' | 'STRICT'>('STANDARD');
  const [touched, setTouched] = useState(false);

  const durationValue = parseInteger(duration);
  const lateEntryValue = lateEntry.trim() === '' ? null : parseInteger(lateEntry);
  const poolDrawValue = poolDraw.trim() === '' ? null : parseInteger(poolDraw);
  const problems = {
    course: courseId ? '' : 'Choose a course.',
    name: name.trim() ? '' : 'Enter a name.',
    duration: durationValue !== null && durationValue >= 1 && durationValue <= 720 ? '' : 'Enter 1 to 720 minutes.',
    lateEntry:
      lateEntry.trim() === '' || (lateEntryValue !== null && lateEntryValue >= 0 && lateEntryValue <= 720) ? '' : 'Enter 0 to 720 minutes, or leave empty.',
    poolDraw:
      mode !== 'RANDOM_POOL' || poolDraw.trim() === '' || (poolDrawValue !== null && poolDrawValue >= 1 && poolDrawValue <= 100)
        ? ''
        : 'Enter 1 to 100, or leave empty.',
    schedule: start && end && new Date(end) <= new Date(start) ? 'The end must be after the start.' : '',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid || durationValue === null) return;
    const input: ExamCreateInput = {
      course_id: courseId,
      name: name.trim(),
      duration_minutes: durationValue,
      scheduled_start: fromDateTimeLocal(start),
      scheduled_end: fromDateTimeLocal(end),
      compiler_standard: standard,
      question_mode: mode,
      shuffle_questions: shuffle,
      pool_draw_count: mode === 'RANDOM_POOL' ? poolDrawValue : null,
      is_mock: mock,
      late_entry_minutes: lateEntryValue,
      policy_preset: preset,
    };
    const created = await action.run(() => backend.createExam(input));
    if (created) navigate(`/exams/${created.id}/setup`);
  }

  const courseOptions = (courses.data ?? []).filter((course: Course) => !course.is_archived);

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title="Create examination"
      description="The examination starts as a draft. Add questions and a roster before publishing it."
      size="lg"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Creating…">
            Create examination
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="grid gap-3 sm:grid-cols-2">
        <ErrorNotice error={courses.error} onRetry={courses.reload} className="sm:col-span-2" />
        <SelectField
          label="Course"
          required
          value={courseId}
          onChange={(event) => setCourseId(event.target.value)}
          placeholder={courses.loading ? 'Loading courses…' : 'Choose a course'}
          options={courseOptions.map((course) => ({ value: course.id, label: `${course.code} · ${course.name}` }))}
          error={touched ? problems.course : undefined}
          hint={
            !courses.loading && courseOptions.length === 0 ? 'You are not an instructor on any course. Ask a system administrator.' : undefined
          }
        />
        <TextField
          label="Name"
          required
          maxLength={200}
          value={name}
          onChange={(event) => setName(event.target.value)}
          error={touched ? problems.name : undefined}
        />
        <TextField
          label="Duration in minutes"
          required
          inputMode="numeric"
          value={duration}
          onChange={(event) => setDuration(event.target.value)}
          error={touched ? problems.duration : undefined}
        />
        <SelectField
          label="Compiler standard"
          value={standard}
          onChange={(event) => setStandard(event.target.value as CompilerStandard)}
          options={COMPILER_STANDARDS.map((value) => ({ value, label: value.toUpperCase() }))}
        />
        <TextField label="Scheduled start" type="datetime-local" value={start} onChange={(event) => setStart(event.target.value)} hint="Your local time." />
        <TextField
          label="Scheduled end"
          type="datetime-local"
          value={end}
          onChange={(event) => setEnd(event.target.value)}
          error={problems.schedule || undefined}
        />
        <SelectField
          label="Question mode"
          value={mode}
          onChange={(event) => setMode(event.target.value as QuestionMode)}
          options={QUESTION_MODES.map((value) => ({ value, label: questionModeLabel(value) }))}
        />
        {mode === 'RANDOM_POOL' ? (
          <TextField
            label="Questions drawn per student"
            inputMode="numeric"
            value={poolDraw}
            onChange={(event) => setPoolDraw(event.target.value)}
            error={touched ? problems.poolDraw : undefined}
            hint="Leave empty to give every pool question."
          />
        ) : (
          <div className="hidden sm:block" />
        )}
        <TextField
          label="Late entry allowed for (minutes)"
          inputMode="numeric"
          value={lateEntry}
          onChange={(event) => setLateEntry(event.target.value)}
          error={touched ? problems.lateEntry : undefined}
          hint="Minutes after the start during which students may still enter. Leave empty for no cut-off."
        />
        <SelectField
          label="Policy preset"
          value={preset}
          onChange={(event) => setPreset(event.target.value as typeof preset)}
          options={[
            { value: 'MONITOR', label: 'Monitor: record only' },
            { value: 'STANDARD', label: 'Standard: warn, suspend on serious events' },
            { value: 'STRICT', label: 'Strict: suspend or finalise' },
          ]}
          hint="Every setting can be changed later on the Policy tab."
        />
        <Checkbox label="Shuffle the order of questions for each student" checked={shuffle} onChange={(event) => setShuffle(event.target.checked)} />
        <Checkbox
          label="Mock examination"
          hint="For practice and equipment checks. Shown to students as a mock."
          checked={mock}
          onChange={(event) => setMock(event.target.checked)}
        />
        <ErrorNotice error={action.error} className="sm:col-span-2" />
      </form>
    </Modal>
  );
}
