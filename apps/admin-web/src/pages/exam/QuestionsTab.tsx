import { useId, useState, type FormEvent } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal } from '../../components/Dialog';
import { EmptyState, ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { Checkbox, Fieldset, SelectField, TextArea, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { StudentPicker, useRoster } from '../../components/StudentPicker';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { can } from '../../lib/capabilities';
import { parseInteger } from '../../lib/format';
import { questionModeLabel } from '../../lib/labels';
import { backend } from '../../services/api';
import type { AssignmentPreview, Group, MatchMode, Question, QuestionInput, TestCase, TestCaseInput, TestCaseKind } from '../../types/api';
import { useExam } from './ExamLayout';

export function QuestionsTab() {
  const { exam, reload: reloadExam } = useExam();
  const notify = useToast();
  const manage = can(exam.capabilities, 'MANAGE_EXAM');
  const finished = exam.status === 'ENDED' || exam.status === 'CANCELLED';
  const editable = manage && !finished;
  const questions = useResource((signal) => backend.listQuestions(exam.id, signal), [exam.id]);
  const groups = useResource((signal) => backend.listGroups(exam.id, signal), [exam.id]);
  const reorder = useAction();
  const [editing, setEditing] = useState<Question | 'new' | null>(null);
  const [deleting, setDeleting] = useState<Question | null>(null);

  function refresh() {
    questions.reload();
    reloadExam();
  }

  async function move(index: number, offset: -1 | 1) {
    const list = questions.data ?? [];
    const target = index + offset;
    if (target < 0 || target >= list.length) return;
    const next = [...list];
    const [moved] = next.splice(index, 1);
    if (!moved) return;
    next.splice(target, 0, moved);
    const done = await reorder.run(async () => {
      // Renumber from 1 and send only the questions whose position changed.
      for (const [position, question] of next.entries()) {
        if (question.position !== position + 1) await backend.updateQuestion(question.id, { position: position + 1 });
      }
      return true;
    });
    if (done) notify(`Moved "${moved.title}" to position ${target + 1}.`);
    questions.reload();
  }

  const showAssignment = exam.question_mode !== 'COMMON';

  return (
    <div className="space-y-4">
      <h2 className="sr-only">Questions</h2>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-ink-muted">
          Question mode: <span className="font-medium text-ink">{questionModeLabel(exam.question_mode)}</span>.
          {manage ? ' Hidden test cases are never sent to students.' : ' Hidden test cases are shown only to those who manage the examination.'}
        </p>
        {editable ? (
          <Button variant="primary" onClick={() => setEditing('new')}>
            Add question
          </Button>
        ) : null}
      </div>

      {manage && (exam.status === 'ACTIVE' || exam.status === 'PAUSED') ? (
        <Notice tone="info" title="The examination is running">
          Questions that have been issued to students can no longer be changed or deleted.
        </Notice>
      ) : null}
      <ErrorNotice error={reorder.error} />

      <ResourceView resource={questions} label="Loading questions…">
        {(list) =>
          list.length === 0 ? (
            <EmptyState title="No questions yet">{editable ? 'Add the first question. An examination needs at least one to be published.' : null}</EmptyState>
          ) : (
            <ol className="space-y-3">
              {list.map((question, index) => (
                <li key={question.id}>
                  <QuestionCard
                    question={question}
                    number={index + 1}
                    groups={groups.data ?? []}
                    editable={editable}
                    showAssignment={showAssignment}
                    canMoveUp={index > 0 && !reorder.pending}
                    canMoveDown={index < list.length - 1 && !reorder.pending}
                    onMove={(offset) => void move(index, offset)}
                    onEdit={() => setEditing(question)}
                    onDelete={() => setDeleting(question)}
                    onChanged={refresh}
                  />
                </li>
              ))}
            </ol>
          )
        }
      </ResourceView>

      {manage ? <AssignmentPanel questions={questions.data ?? []} /> : null}

      {editing ? (
        <QuestionDialog
          examId={exam.id}
          question={editing === 'new' ? null : editing}
          groups={groups.data ?? []}
          showAssignment={showAssignment}
          onClose={() => setEditing(null)}
          onSaved={refresh}
        />
      ) : null}

      {deleting ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setDeleting(null))}
          title={`Delete "${deleting.title}"?`}
          description="The question and all of its test cases are removed. This cannot be undone."
          confirmLabel="Delete question"
          variant="danger"
          onConfirm={async () => {
            await backend.deleteQuestion(deleting.id);
            notify('Question deleted.');
            refresh();
          }}
        />
      ) : null}
    </div>
  );
}

interface QuestionCardProps {
  question: Question;
  number: number;
  groups: readonly Group[];
  editable: boolean;
  showAssignment: boolean;
  canMoveUp: boolean;
  canMoveDown: boolean;
  onMove: (offset: -1 | 1) => void;
  onEdit: () => void;
  onDelete: () => void;
  onChanged: () => void;
}

function QuestionCard({ question, number, groups, editable, showAssignment, canMoveUp, canMoveDown, onMove, onEdit, onDelete, onChanged }: QuestionCardProps) {
  const notify = useToast();
  const [caseEditing, setCaseEditing] = useState<TestCase | 'new' | null>(null);
  const [caseDeleting, setCaseDeleting] = useState<TestCase | null>(null);
  const groupName = question.group_id ? (groups.find((group) => group.id === question.group_id)?.name ?? 'Unknown group') : null;
  const samples = question.test_cases.filter((testCase) => testCase.kind === 'SAMPLE').length;

  return (
    <Section
      level={3}
      title={
        <>
          <span className="text-ink-muted">Question {number}.</span> {question.title}
        </>
      }
      description={`${question.marks} ${question.marks === 1 ? 'mark' : 'marks'} · ${samples} sample ${samples === 1 ? 'case' : 'cases'} · ${
        question.hidden_case_count
      } hidden ${question.hidden_case_count === 1 ? 'case' : 'cases'}`}
      actions={
        editable ? (
          <>
            <Button size="sm" onClick={() => onMove(-1)} disabled={!canMoveUp} aria-label={`Move question ${number} up`}>
              Move up
            </Button>
            <Button size="sm" onClick={() => onMove(1)} disabled={!canMoveDown} aria-label={`Move question ${number} down`}>
              Move down
            </Button>
            <Button size="sm" onClick={onEdit} aria-label={`Edit question ${number}: ${question.title}`}>
              Edit
            </Button>
            <Button size="sm" onClick={onDelete} aria-label={`Delete question ${number}: ${question.title}`}>
              Delete
            </Button>
          </>
        ) : undefined
      }
    >
      {showAssignment ? (
        <p className="mb-2 flex flex-wrap gap-1.5">
          <Badge tone="neutral">{question.set_label ? `Set ${question.set_label}` : 'No set label'}</Badge>
          <Badge tone="neutral">{groupName ? `Group ${groupName}` : 'All groups'}</Badge>
          <Badge tone="neutral">{question.in_pool ? 'In the random pool' : 'Always included'}</Badge>
        </p>
      ) : null}

      <details>
        <summary className="cursor-pointer text-sm font-medium text-link">Question text and starter code</summary>
        <div className="mt-2 space-y-2 text-sm">
          <TextBlock label="Statement" text={question.body} />
          <TextBlock label="Input format" text={question.input_format} />
          <TextBlock label="Output format" text={question.output_format} />
          <TextBlock label="Constraints" text={question.constraints_text} />
          <TextBlock label="Starter code" text={question.starter_code} code />
          {question.limits && Object.keys(question.limits).length > 0 ? (
            <p className="text-xs text-ink-muted">
              Limits for this question:{' '}
              {Object.entries(question.limits)
                .map(([key, value]) => `${key} = ${value}`)
                .join(', ')}
            </p>
          ) : null}
        </div>
      </details>

      <div className="mt-3">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-semibold text-ink">Test cases</h4>
          {editable ? (
            <Button size="sm" onClick={() => setCaseEditing('new')} aria-label={`Add a test case to question ${number}`}>
              Add test case
            </Button>
          ) : null}
        </div>
        {question.test_cases.length === 0 ? (
          <p className="text-sm text-ink-muted">No test cases{editable ? '. Add a sample case so students can check their work.' : '.'}</p>
        ) : (
          <DataTable caption={`Test cases of question ${number}`}>
            <thead>
              <tr>
                <Th>#</Th>
                <Th>Kind</Th>
                <Th>Input</Th>
                <Th>Expected output</Th>
                <Th>Match</Th>
                <Th>Limits</Th>
                <Th>Weight</Th>
                {editable ? <Th>Actions</Th> : null}
              </tr>
            </thead>
            <tbody>
              {question.test_cases.map((testCase) => (
                <tr key={testCase.id}>
                  <Td className="tabular">{testCase.position}</Td>
                  <Td>
                    <Badge tone={testCase.kind === 'HIDDEN' ? 'warning' : 'info'}>{testCase.kind === 'HIDDEN' ? 'Hidden' : 'Sample'}</Badge>
                  </Td>
                  <Td>
                    <Excerpt text={testCase.stdin_text} />
                  </Td>
                  <Td>
                    <Excerpt text={testCase.expected_stdout} />
                  </Td>
                  <Td>{testCase.match_mode === 'EXACT' ? 'Exact' : 'Ignore extra whitespace'}</Td>
                  <Td className="tabular whitespace-nowrap">
                    {testCase.cpu_time_ms || testCase.memory_kb
                      ? [testCase.cpu_time_ms ? `${testCase.cpu_time_ms} ms` : null, testCase.memory_kb ? `${testCase.memory_kb} KB` : null]
                          .filter(Boolean)
                          .join(', ')
                      : 'Default'}
                  </Td>
                  <Td className="tabular">{testCase.weight}</Td>
                  {editable ? (
                    <Td className="whitespace-nowrap">
                      <Button size="sm" variant="quiet" onClick={() => setCaseEditing(testCase)} aria-label={`Edit test case ${testCase.position} of question ${number}`}>
                        Edit
                      </Button>
                      <Button size="sm" variant="quiet" onClick={() => setCaseDeleting(testCase)} aria-label={`Delete test case ${testCase.position} of question ${number}`}>
                        Delete
                      </Button>
                    </Td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </div>

      {caseEditing ? (
        <TestCaseDialog
          questionId={question.id}
          testCase={caseEditing === 'new' ? null : caseEditing}
          onClose={() => setCaseEditing(null)}
          onSaved={onChanged}
        />
      ) : null}
      {caseDeleting ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setCaseDeleting(null))}
          title={`Delete test case ${caseDeleting.position}?`}
          description="This cannot be undone."
          confirmLabel="Delete test case"
          variant="danger"
          onConfirm={async () => {
            await backend.deleteTestCase(caseDeleting.id);
            notify('Test case deleted.');
            onChanged();
          }}
        />
      ) : null}
    </Section>
  );
}

function TextBlock({ label, text, code = false }: { label: string; text: string; code?: boolean }) {
  if (!text) return null;
  return (
    <div>
      <p className="text-xs font-medium text-ink-muted">{label}</p>
      <pre className={`mt-0.5 overflow-x-auto rounded-md border border-line bg-raised p-2 whitespace-pre-wrap ${code ? 'font-mono text-xs' : 'font-sans text-sm'}`}>{text}</pre>
    </div>
  );
}

/** The first lines of a test input or output, shown as text. */
function Excerpt({ text }: { text: string }) {
  if (text === '') return <span className="text-ink-muted">(empty)</span>;
  const shortened = text.length > 160 ? `${text.slice(0, 160)}…` : text;
  return <pre className="max-w-xs overflow-x-auto font-mono text-xs whitespace-pre-wrap">{shortened}</pre>;
}

// ----- question form ---------------------------------------------------------

interface QuestionDialogProps {
  examId: string;
  question: Question | null;
  groups: readonly Group[];
  showAssignment: boolean;
  onClose: () => void;
  onSaved: () => void;
}

function QuestionDialog({ examId, question, groups, showAssignment, onClose, onSaved }: QuestionDialogProps) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const [title, setTitle] = useState(question?.title ?? '');
  const [body, setBody] = useState(question?.body ?? '');
  const [inputFormat, setInputFormat] = useState(question?.input_format ?? '');
  const [outputFormat, setOutputFormat] = useState(question?.output_format ?? '');
  const [constraints, setConstraints] = useState(question?.constraints_text ?? '');
  const [marks, setMarks] = useState(String(question?.marks ?? 10));
  const [starter, setStarter] = useState(question?.starter_code ?? '#include <stdio.h>\n\nint main(void) {\n    return 0;\n}\n');
  const [setLabel, setSetLabel] = useState(question?.set_label ?? '');
  const [groupId, setGroupId] = useState(question?.group_id ?? '');
  const [inPool, setInPool] = useState(question?.in_pool ?? true);
  const [cpu, setCpu] = useState(question?.limits?.cpu_time_ms ? String(question.limits.cpu_time_ms) : '');
  const [memory, setMemory] = useState(question?.limits?.memory_kb ? String(question.limits.memory_kb) : '');
  const [touched, setTouched] = useState(false);

  const marksValue = parseInteger(marks);
  const cpuValue = cpu.trim() === '' ? null : parseInteger(cpu);
  const memoryValue = memory.trim() === '' ? null : parseInteger(memory);
  const problems = {
    title: title.trim() ? '' : 'Enter a title.',
    marks: marksValue !== null && marksValue >= 0 && marksValue <= 1000 ? '' : 'Enter 0 to 1000.',
    cpu: cpu.trim() === '' || (cpuValue !== null && cpuValue > 0) ? '' : 'Enter a positive whole number, or leave empty.',
    memory: memory.trim() === '' || (memoryValue !== null && memoryValue > 0) ? '' : 'Enter a positive whole number, or leave empty.',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid || marksValue === null) return;
    // Keep any other limits already stored on the question; replace only the two edited here.
    const limits: Record<string, number> = { ...(question?.limits ?? {}) };
    delete limits.cpu_time_ms;
    delete limits.memory_kb;
    if (cpuValue !== null) limits.cpu_time_ms = cpuValue;
    if (memoryValue !== null) limits.memory_kb = memoryValue;
    const input: QuestionInput = {
      title: title.trim(),
      body,
      input_format: inputFormat,
      output_format: outputFormat,
      constraints_text: constraints,
      marks: marksValue,
      starter_code: starter,
      set_label: setLabel.trim() || null,
      group_id: groupId || null,
      in_pool: inPool,
      limits: Object.keys(limits).length > 0 ? limits : null,
    };
    const saved = await action.run(() => (question ? backend.updateQuestion(question.id, input) : backend.createQuestion(examId, input)));
    if (saved) {
      notify(question ? 'Question saved.' : 'Question added.');
      onSaved();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={question ? `Edit question: ${question.title}` : 'Add question'}
      size="lg"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Saving…">
            {question ? 'Save question' : 'Add question'}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
          <TextField label="Title" required maxLength={200} value={title} onChange={(event) => setTitle(event.target.value)} error={touched ? problems.title : undefined} />
          <TextField label="Marks" inputMode="numeric" value={marks} onChange={(event) => setMarks(event.target.value)} error={touched ? problems.marks : undefined} />
        </div>
        <TextArea label="Statement" rows={6} maxLength={20000} value={body} onChange={(event) => setBody(event.target.value)} hint="Shown to students as plain text." />
        <div className="grid gap-3 sm:grid-cols-2">
          <TextArea label="Input format" rows={3} maxLength={5000} value={inputFormat} onChange={(event) => setInputFormat(event.target.value)} />
          <TextArea label="Output format" rows={3} maxLength={5000} value={outputFormat} onChange={(event) => setOutputFormat(event.target.value)} />
        </div>
        <TextArea label="Constraints" rows={2} maxLength={5000} value={constraints} onChange={(event) => setConstraints(event.target.value)} />
        <TextArea label="Starter code" code rows={7} maxLength={20000} value={starter} onChange={(event) => setStarter(event.target.value)} />

        {showAssignment ? (
          <Fieldset legend="Who receives this question">
            <div className="grid gap-3 sm:grid-cols-2">
              <TextField
                label="Set label"
                maxLength={40}
                value={setLabel}
                onChange={(event) => setSetLabel(event.target.value)}
                hint="Used by the multiple-sets mode. Questions without a label go to every set."
              />
              <SelectField
                label="Group"
                value={groupId}
                onChange={(event) => setGroupId(event.target.value)}
                placeholder="Every group"
                options={groups.map((group) => ({ value: group.id, label: group.name }))}
                hint="Used by the one-set-per-group mode. Groups come from the roster."
              />
              <Checkbox
                label="Part of the random pool"
                hint="Used by the random-pool mode. Untick to give this question to every student."
                checked={inPool}
                onChange={(event) => setInPool(event.target.checked)}
              />
            </div>
          </Fieldset>
        ) : null}

        <Fieldset legend="Limits for this question (optional)">
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField
              label="CPU time (ms)"
              inputMode="numeric"
              value={cpu}
              onChange={(event) => setCpu(event.target.value)}
              error={touched ? problems.cpu : undefined}
              hint="Leave empty to use the examination policy."
            />
            <TextField
              label="Memory (KB)"
              inputMode="numeric"
              value={memory}
              onChange={(event) => setMemory(event.target.value)}
              error={touched ? problems.memory : undefined}
              hint="Leave empty to use the examination policy."
            />
          </div>
        </Fieldset>
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}

// ----- test case form --------------------------------------------------------

function TestCaseDialog({ questionId, testCase, onClose, onSaved }: { questionId: string; testCase: TestCase | null; onClose: () => void; onSaved: () => void }) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const [kind, setKind] = useState<TestCaseKind>(testCase?.kind ?? 'SAMPLE');
  const [stdin, setStdin] = useState(testCase?.stdin_text ?? '');
  const [expected, setExpected] = useState(testCase?.expected_stdout ?? '');
  const [matchMode, setMatchMode] = useState<MatchMode>(testCase?.match_mode ?? 'WHITESPACE_NORMALIZED');
  const [cpu, setCpu] = useState(testCase?.cpu_time_ms ? String(testCase.cpu_time_ms) : '');
  const [memory, setMemory] = useState(testCase?.memory_kb ? String(testCase.memory_kb) : '');
  const [weight, setWeight] = useState(String(testCase?.weight ?? 1));
  const [explanation, setExplanation] = useState(testCase?.explanation ?? '');
  const [touched, setTouched] = useState(false);

  const cpuValue = cpu.trim() === '' ? null : parseInteger(cpu);
  const memoryValue = memory.trim() === '' ? null : parseInteger(memory);
  const weightValue = parseInteger(weight);
  const problems = {
    cpu: cpu.trim() === '' || (cpuValue !== null && cpuValue >= 100 && cpuValue <= 10000) ? '' : 'Enter 100 to 10000, or leave empty.',
    memory: memory.trim() === '' || (memoryValue !== null && memoryValue >= 8192 && memoryValue <= 524288) ? '' : 'Enter 8192 to 524288, or leave empty.',
    weight: weightValue !== null && weightValue >= 0 && weightValue <= 100 ? '' : 'Enter 0 to 100.',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid || weightValue === null) return;
    const input: TestCaseInput = {
      kind,
      stdin_text: stdin,
      expected_stdout: expected,
      match_mode: matchMode,
      cpu_time_ms: cpuValue,
      memory_kb: memoryValue,
      weight: weightValue,
      explanation,
    };
    const saved = await action.run(() => (testCase ? backend.updateTestCase(testCase.id, input) : backend.createTestCase(questionId, input)));
    if (saved) {
      notify(testCase ? 'Test case saved.' : 'Test case added.');
      onSaved();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={testCase ? `Edit test case ${testCase.position}` : 'Add test case'}
      size="lg"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Saving…">
            {testCase ? 'Save test case' : 'Add test case'}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <SelectField
            label="Kind"
            value={kind}
            onChange={(event) => setKind(event.target.value as TestCaseKind)}
            options={[
              { value: 'SAMPLE', label: 'Sample: students see it and can run it' },
              { value: 'HIDDEN', label: 'Hidden: used for evaluation only' },
            ]}
          />
          <SelectField
            label="Output comparison"
            value={matchMode}
            onChange={(event) => setMatchMode(event.target.value as MatchMode)}
            options={[
              { value: 'WHITESPACE_NORMALIZED', label: 'Ignore differences in whitespace' },
              { value: 'EXACT', label: 'Exact, character for character' },
            ]}
          />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <TextArea label="Standard input" code rows={6} maxLength={65536} value={stdin} onChange={(event) => setStdin(event.target.value)} />
          <TextArea label="Expected standard output" code rows={6} maxLength={65536} value={expected} onChange={(event) => setExpected(event.target.value)} />
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <TextField
            label="CPU time limit (ms)"
            inputMode="numeric"
            value={cpu}
            onChange={(event) => setCpu(event.target.value)}
            error={touched ? problems.cpu : undefined}
            hint="Optional."
          />
          <TextField
            label="Memory limit (KB)"
            inputMode="numeric"
            value={memory}
            onChange={(event) => setMemory(event.target.value)}
            error={touched ? problems.memory : undefined}
            hint="Optional."
          />
          <TextField label="Weight" inputMode="numeric" value={weight} onChange={(event) => setWeight(event.target.value)} error={touched ? problems.weight : undefined} />
        </div>
        <TextArea
          label="Explanation"
          rows={2}
          maxLength={2000}
          value={explanation}
          onChange={(event) => setExplanation(event.target.value)}
          hint={kind === 'SAMPLE' ? 'Shown to students with the sample.' : 'For staff only.'}
        />
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}

// ----- assignment preview ----------------------------------------------------

function AssignmentPanel({ questions }: { questions: readonly Question[] }) {
  const { exam } = useExam();
  const notify = useToast();
  const roster = useRoster(exam.id);
  const preview = useAction();
  const save = useAction();
  const [userId, setUserId] = useState('');
  const [result, setResult] = useState<AssignmentPreview | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const individual = exam.question_mode === 'INDIVIDUAL';
  const beforeStart = exam.status === 'DRAFT' || exam.status === 'PUBLISHED';

  async function load(target: string) {
    setUserId(target);
    setResult(null);
    if (!target) return;
    const data = await preview.run(() => backend.assignmentPreview(exam.id, target));
    if (data) {
      setResult(data);
      setChosen(data.stored ? data.questions.map((question) => question.id) : []);
    }
  }

  async function saveAssignment() {
    const done = await save.run(() => backend.setAssignment(exam.id, userId, chosen));
    if (done) {
      notify(`Assigned ${done.assigned} ${done.assigned === 1 ? 'question' : 'questions'}.`);
      void load(userId);
    }
  }

  return (
    <Section
      title="Assignment preview"
      description="Check which questions one student will receive. Before the start this is a forecast; once the examination starts the assignment is fixed."
    >
      <ErrorNotice error={roster.error} onRetry={roster.reload} className="mb-3" />
      <StudentPicker students={roster.data ?? []} value={userId} onChange={(value) => void load(value)} />
      <ErrorNotice error={preview.error} className="mt-3" />
      {preview.pending ? (
        <p role="status" className="mt-3 text-sm text-ink-muted">
          Loading the preview…
        </p>
      ) : null}
      {result ? (
        <div className="mt-3">
          <p className="text-sm text-ink-muted">
            {result.stored ? 'These questions have been issued to this student.' : 'Forecast for this student.'}
            {result.assigned_set ? ` Assigned set: ${result.assigned_set}.` : ''}
          </p>
          {result.questions.length === 0 ? (
            <p className="mt-2 text-sm">No questions would be given to this student.</p>
          ) : (
            <ol className="mt-2 list-decimal space-y-0.5 pl-6 text-sm">
              {result.questions.map((question) => (
                <li key={question.id}>
                  {question.title} <span className="text-ink-muted">({question.marks} marks{question.set_label ? `, set ${question.set_label}` : ''})</span>
                </li>
              ))}
            </ol>
          )}

          {individual && beforeStart ? (
            <Fieldset legend="Assign questions to this student" className="mt-3">
              <p className="mb-2 text-xs text-ink-muted">Tick the questions in the order the student should receive them.</p>
              <div className="space-y-1">
                {questions.map((question) => (
                  <Checkbox
                    key={question.id}
                    label={`${question.title}${chosen.includes(question.id) ? ` (position ${chosen.indexOf(question.id) + 1})` : ''}`}
                    checked={chosen.includes(question.id)}
                    onChange={(event) =>
                      setChosen((current) => (event.target.checked ? [...current, question.id] : current.filter((id) => id !== question.id)))
                    }
                  />
                ))}
              </div>
              <ErrorNotice error={save.error} className="mt-2" />
              <div className="mt-3">
                <Button variant="primary" busy={save.pending} disabled={chosen.length === 0} onClick={() => void saveAssignment()}>
                  Save assignment
                </Button>
              </div>
            </Fieldset>
          ) : null}
        </div>
      ) : null}
    </Section>
  );
}
