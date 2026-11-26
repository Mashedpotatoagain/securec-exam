import type { JobView, PaperQuestion, RunOutcome } from '@securec/shared-types';
import { formatCountdown } from '@securec/shared-validation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { type GuardedField, installPasteGuard, textAreaField } from '../../security/pasteGuard';
import type { AppController } from '../app/controller';
import { Dialog } from '../components/Dialog';
import { EditorPane } from '../editor/EditorPane';
import type { ThemeName } from '../editor/monacoSetup';
import { LOCK_TEXT } from '../exam/lock';
import type { ExamRuntime, ExamState } from '../exam/runtime';
import { bridge } from '../lib/bridge';
import { useStore } from '../lib/store';
import { SessionRecordsDialog } from './SessionRecords';

const RUN_LABEL: Record<RunOutcome, string> = {
  SUCCESS: 'Ran successfully',
  RUNTIME_ERROR: 'Runtime error',
  SEGMENTATION_FAULT: 'Segmentation fault',
  TIME_LIMIT_EXCEEDED: 'Time limit exceeded',
  MEMORY_LIMIT_EXCEEDED: 'Memory limit exceeded',
  OUTPUT_LIMIT_EXCEEDED: 'Output limit exceeded',
  SERVICE_UNAVAILABLE: 'Execution service unavailable',
  CANCELLED: 'Execution cancelled',
  NOT_RUN: 'Not run',
};

const COMPILE_LABEL: Record<JobView['compile']['outcome'], string> = {
  SUCCESS: 'Compiled successfully',
  SUCCESS_WITH_WARNINGS: 'Compiled with warnings',
  ERROR: 'Compilation error',
  TIMEOUT: 'Compilation timed out',
  UNAVAILABLE: 'Compile service unavailable',
  NOT_COMPILED: 'Not compiled yet',
};

const PROGRESS_LABEL = { NOT_STARTED: 'Not started', IN_PROGRESS: 'In progress', SUBMITTED: 'Marked as submitted' } as const;

function systemTheme(): ThemeName {
  if (window.matchMedia('(forced-colors: active)').matches || window.matchMedia('(prefers-contrast: more)').matches) return 'contrast';
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function ExamScreen({ app, runtime }: { app: AppController; runtime: ExamRuntime }) {
  const state = useStore(runtime.store);
  const [theme, setTheme] = useState<ThemeName>(systemTheme);
  const [fontSize, setFontSize] = useState(15);
  const [dialog, setDialog] = useState<'submit' | 'exit' | 'help' | 'records' | null>(null);
  const [helpText, setHelpText] = useState('');
  const [exitReason, setExitReason] = useState('');
  const editorField = useRef<GuardedField | null>(null);
  const stdinRef = useRef<HTMLTextAreaElement>(null);
  const policy = state.session.policy;
  const question = state.questions.find((q) => q.id === state.activeQuestionId) ?? state.questions[0];

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  // The paste guard covers the whole document while the examination screen is shown.
  useEffect(() => {
    const guard = installPasteGuard(
      document,
      () => {
        const fields: GuardedField[] = [];
        if (editorField.current) fields.push(editorField.current);
        if (stdinRef.current) fields.push(stdinField(stdinRef.current));
        return fields;
      },
      {
        allowInternalClipboard: () => runtime.store.get().session.policy.allow_internal_clipboard,
        onBlocked: (info) => runtime.reportBlockedPaste(info),
        describe: (field) => (field === null ? 'other' : field === editorField.current ? 'editor' : 'input'),
      },
    );
    return () => guard.dispose();
  }, [runtime]);

  // Activity for the idle indicator: only the fact of an interaction, throttled.
  useEffect(() => {
    let last = 0;
    const note = () => {
      const now = performance.now();
      if (now - last > 1000) {
        last = now;
        runtime.activity.noteInterfaceInteraction();
      }
    };
    const types = ['pointerdown', 'keydown', 'wheel'] as const;
    for (const type of types) document.addEventListener(type, note, { passive: true, capture: true });
    return () => {
      for (const type of types) document.removeEventListener(type, note, { capture: true });
    };
  }, [runtime]);

  useEffect(() => {
    if (state.closeRequested) setDialog('exit');
  }, [state.closeRequested]);

  const onField = useCallback((field: GuardedField | null) => {
    editorField.current = field;
  }, []);

  const zoom = (delta: number) => setFontSize((size) => Math.min(30, Math.max(11, size + delta)));

  if (state.finished) return <Finished app={app} state={state} runtime={runtime} />;
  if (!question) {
    return (
      <main className="entry">
        <section className="card">
          <h1>No questions are assigned to you</h1>
          <p role="alert">Tell an invigilator. Your session is open and the clock is running.</p>
        </section>
      </main>
    );
  }

  const locked = state.lock !== null;
  const remaining = state.remainingSeconds;
  const lowTime = remaining !== null && remaining <= 300;
  const jobActive = state.jobBusy || state.job?.status === 'QUEUED' || state.job?.status === 'RUNNING';

  return (
    <div className="exam" data-testid="exam-screen" data-lock={state.lock ?? ''}>
      <header className="exam-header">
        <div className="exam-title">
          <span className="brand">{state.session.institution}</span>
          <strong>{state.session.examination.name}</strong>
          {state.session.examination.is_mock ? <span className="tag">Practice</span> : null}
        </div>
        <div className="exam-identity" aria-label="Candidate">
          <span>{state.session.student.name}</span>
          <span className="mono">{state.session.student.roll_number}</span>
          {state.session.student.group ? <span>Group {state.session.student.group}</span> : null}
          <span className="mono" title="Session identifier">
            {state.session.session_code}
          </span>
        </div>
        <div className="exam-status">
          <StatusPill
            label="Time remaining"
            tone={lowTime ? 'warn' : 'ok'}
            value={state.session.exam_status === 'PAUSED' ? 'Paused' : remaining === null ? '--:--' : formatCountdown(remaining)}
            testId="countdown"
            timer
          />
          <StatusPill
            label="Connection"
            tone={state.connection === 'online' ? 'ok' : state.connection === 'reconnecting' ? 'warn' : 'bad'}
            value={state.connection === 'online' ? 'Connected' : state.connection === 'reconnecting' ? 'Reconnecting' : 'Offline'}
            testId="connection"
          />
          <StatusPill
            label="Autosave"
            tone={state.save.state === 'saved' ? 'ok' : state.save.state === 'error' || state.save.state === 'offline' ? 'bad' : 'warn'}
            value={state.save.state === 'saved' ? 'Saved' : state.save.state === 'unsaved' ? 'Saving' : state.save.state === 'unsynced' ? 'Sending' : state.save.state === 'offline' ? 'Saved locally' : state.save.state === 'held' ? 'Held' : 'Not saved'}
            title={state.save.message}
            testId="autosave"
          />
          <StatusPill
            label="Examination mode"
            tone={state.examMode?.ok && (state.examMode.kiosk || state.examMode.simulated) ? 'ok' : 'warn'}
            value={
              !state.examMode?.ok
                ? 'Not active'
                : state.examMode.kiosk || state.examMode.simulated
                  ? 'Active'
                  : 'Active, not full screen'
            }
            title={state.examMode?.detail ?? 'Examination mode is released.'}
            testId="exam-mode"
          />
        </div>
        <div className="exam-tools">
          <button type="button" onClick={() => zoom(-1)} aria-label="Smaller text" title="Smaller text">
            A−
          </button>
          <button type="button" onClick={() => zoom(1)} aria-label="Larger text" title="Larger text">
            A+
          </button>
          <label className="visually-hidden" htmlFor="theme">
            Colour theme
          </label>
          <select id="theme" value={theme} onChange={(e) => setTheme(e.target.value as ThemeName)}>
            <option value="light">Light</option>
            <option value="dark">Dark</option>
            <option value="contrast">High contrast</option>
          </select>
          <button type="button" className="danger" onClick={() => setDialog('exit')} data-testid="emergency-exit">
            Emergency exit
          </button>
        </div>
      </header>

      <div className="visually-hidden" role="status" aria-live="polite">
        {state.timeAnnouncement}
      </div>

      <div className="exam-body">
        <QuestionPanel runtime={runtime} state={state} question={question} />

        <section className="work" aria-label="Answer">
          <div className="toolbar" role="toolbar" aria-label="Examination controls">
            <button type="button" onClick={() => void runtime.save()} disabled={locked} data-testid="save">
              Save
            </button>
            <button type="button" onClick={() => void runtime.execute('COMPILE')} disabled={locked || jobActive} data-testid="compile">
              Compile
            </button>
            <button type="button" onClick={() => void runtime.execute('CUSTOM')} disabled={locked || jobActive} data-testid="run">
              Run
            </button>
            <button type="button" onClick={() => void runtime.execute('SAMPLES')} disabled={locked || jobActive || question.samples.length === 0} data-testid="run-samples">
              Run sample tests
            </button>
            <button type="button" onClick={() => void runtime.stopExecution()} disabled={!jobActive} data-testid="stop">
              Stop execution
            </button>
            <span className="toolbar-gap" />
            {policy.allow_question_submit ? (
              <button
                type="button"
                disabled={locked}
                onClick={() => void runtime.markQuestion(question.id, question.status === 'SUBMITTED' ? 'IN_PROGRESS' : 'SUBMITTED')}
              >
                {question.status === 'SUBMITTED' ? 'Reopen question' : 'Submit question'}
              </button>
            ) : null}
            <button type="button" onClick={() => setDialog('help')}>
              Request assistance
            </button>
            <button type="button" onClick={() => setDialog('records')} data-testid="open-records">
              Session records
            </button>
            <button type="button" className="primary" disabled={locked && state.lock !== 'focus'} onClick={() => setDialog('submit')} data-testid="final-submit">
              Final submit
            </button>
          </div>

          <div className="editor-area">
            <div className="watermark" aria-hidden="true">
              {Array.from({ length: 12 }, (_, i) => (
                <span key={i}>
                  {state.session.student.name} · {state.session.student.roll_number} · {state.session.session_code}
                </span>
              ))}
            </div>
            <EditorPane
              runtime={runtime}
              questionId={question.id}
              questionLabel={`${question.label}, ${question.title}`}
              readOnly={locked}
              theme={theme}
              fontSize={fontSize}
              allowCompletion={policy.allow_code_completion}
              largeInsertThreshold={policy.large_insert_threshold}
              onField={onField}
            />
          </div>

          <OutputPanel runtime={runtime} state={state} question={question} stdinRef={stdinRef} locked={locked} />
        </section>

        {state.lock ? (
          <div className="lock" role="alertdialog" aria-modal="false" aria-labelledby="lock-title" data-testid="lock-overlay">
            <div className="lock-card">
              <h2 id="lock-title">{LOCK_TEXT[state.lock].title}</h2>
              <p>{LOCK_TEXT[state.lock].body}</p>
              {state.session.reason && (state.lock === 'suspended' || state.lock === 'recovery') ? <p className="muted">{state.session.reason}</p> : null}
              {state.submitError ? (
                <p className="banner banner-error" role="alert">
                  {state.submitError}
                </p>
              ) : null}
              {state.lock === 'focus' ? (
                <button type="button" className="primary" onClick={() => runtime.acknowledgeFocusReturn()} data-autofocus>
                  Continue the examination
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {state.toast ? (
        <div className={`toast toast-${state.toast.kind}`} role="status" aria-live="polite" data-testid="toast">
          <span>{state.toast.text}</span>
          <button type="button" onClick={() => runtime.dismissToast()} aria-label="Dismiss message">
            Dismiss
          </button>
        </div>
      ) : null}

      {state.warning ? (
        <Dialog
          title={state.warning.title}
          role="alertdialog"
          testId="warning-dialog"
          actions={
            <button type="button" className="primary" onClick={() => runtime.dismissWarning()} data-autofocus>
              I understand
            </button>
          }
        >
          <p>{state.warning.message}</p>
        </Dialog>
      ) : null}

      {dialog === 'submit' ? (
        <Dialog
          title="Submit the examination?"
          onClose={() => setDialog(null)}
          testId="submit-dialog"
          actions={
            <>
              <button
                type="button"
                className="primary"
                data-testid="confirm-submit"
                onClick={() => {
                  setDialog(null);
                  void runtime.submitFinal();
                }}
              >
                Submit and finish
              </button>
              <button type="button" onClick={() => setDialog(null)} data-autofocus>
                Keep working
              </button>
            </>
          }
        >
          <p>After the final submission you cannot change your answers.</p>
          <ul className="submit-list">
            {state.questions.map((q) => {
              const empty = runtime.revisions.getSource(q.id).trim() === '' || runtime.revisions.getSource(q.id) === q.starter_code;
              return (
                <li key={q.id}>
                  <strong>{q.label}</strong> {q.title}: {empty ? 'no answer written' : 'answer written'}
                </li>
              );
            })}
          </ul>
        </Dialog>
      ) : null}

      {dialog === 'exit' ? (
        <Dialog
          title="Leave the examination?"
          role="alertdialog"
          testId="exit-dialog"
          onClose={() => {
            setDialog(null);
            runtime.dismissCloseRequest();
          }}
          actions={
            <>
              <button type="button" className="danger" data-testid="confirm-exit" onClick={() => void app.leaveExam(exitReason.trim())}>
                Leave now
              </button>
              <button
                type="button"
                data-autofocus
                onClick={() => {
                  setDialog(null);
                  runtime.dismissCloseRequest();
                }}
              >
                Stay in the examination
              </button>
            </>
          }
        >
          <p>
            Use this only if you must stop. Your work is saved and the examination window is released at once. The clock keeps
            running, and an invigilator must authorise you before you can continue.
          </p>
          <label htmlFor="exit-reason">Reason (optional)</label>
          <input id="exit-reason" value={exitReason} onChange={(e) => setExitReason(e.target.value)} maxLength={300} />
        </Dialog>
      ) : null}

      {dialog === 'help' ? (
        <Dialog
          title="Request assistance"
          onClose={() => setDialog(null)}
          actions={
            <>
              <button
                type="button"
                className="primary"
                disabled={!helpText.trim()}
                onClick={() => {
                  void runtime.requestAssistance(helpText.trim()).then((sent) => {
                    if (sent) {
                      setHelpText('');
                      setDialog(null);
                    }
                  });
                }}
              >
                Send to invigilator
              </button>
              <button type="button" onClick={() => setDialog(null)}>
                Cancel
              </button>
            </>
          }
        >
          <p>Describe the technical problem. An invigilator will come to you. This is not for questions about the answers.</p>
          <label htmlFor="help-text">Message</label>
          <textarea id="help-text" value={helpText} onChange={(e) => setHelpText(e.target.value)} maxLength={1000} rows={4} data-autofocus />
        </Dialog>
      ) : null}

      {dialog === 'records' ? <SessionRecordsDialog source={runtime} onClose={() => setDialog(null)} /> : null}
    </div>
  );
}

const stdinFields = new WeakMap<HTMLTextAreaElement, GuardedField>();
function stdinField(element: HTMLTextAreaElement): GuardedField {
  let field = stdinFields.get(element);
  if (!field) {
    field = textAreaField(element);
    stdinFields.set(element, field);
  }
  return field;
}

function StatusPill(props: { label: string; value: string; tone: 'ok' | 'warn' | 'bad'; title?: string; testId?: string; timer?: boolean }) {
  // The symbol repeats the tone so that colour is never the only signal.
  const symbol = props.tone === 'ok' ? '●' : props.tone === 'warn' ? '▲' : '■';
  return (
    <span className={`pill pill-${props.tone}`} title={props.title} data-testid={props.testId} role={props.timer ? 'timer' : undefined}>
      <span aria-hidden="true">{symbol}</span>
      <span className="pill-label">{props.label}</span>
      <span className="pill-value">{props.value}</span>
    </span>
  );
}

function QuestionPanel({ runtime, state, question }: { runtime: ExamRuntime; state: ExamState; question: PaperQuestion }) {
  return (
    <aside className="questions" aria-label="Questions">
      <nav aria-label="Question navigator">
        <ul className="question-list">
          {state.questions.map((q) => (
            <li key={q.id}>
              <button
                type="button"
                className={q.id === question.id ? 'active' : ''}
                aria-current={q.id === question.id ? 'true' : undefined}
                onClick={() => runtime.setActiveQuestion(q.id)}
                data-testid={`question-${q.label}`}
              >
                <strong>{q.label}</strong>
                <span>{q.title}</span>
                <span className="muted">
                  {q.marks} marks · {PROGRESS_LABEL[q.status]}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </nav>
      <article className="question-text" aria-label={`${question.label}: ${question.title}`}>
        <h2>
          {question.label}. {question.title} <span className="tag">{question.marks} marks</span>
        </h2>
        <p className="prose">{question.body}</p>
        {question.input_format ? (
          <>
            <h3>Input format</h3>
            <p className="prose">{question.input_format}</p>
          </>
        ) : null}
        {question.output_format ? (
          <>
            <h3>Output format</h3>
            <p className="prose">{question.output_format}</p>
          </>
        ) : null}
        {question.constraints ? (
          <>
            <h3>Constraints</h3>
            <p className="prose mono">{question.constraints}</p>
          </>
        ) : null}
        <p className="muted">
          Limits: {question.limits.cpu_time_ms / 1000} s CPU time, {Math.round(question.limits.memory_kb / 1024)} MB memory.
        </p>
        {question.samples.map((sample, index) => (
          <section key={sample.id} className="sample">
            <h3>Sample {index + 1}</h3>
            <div className="sample-grid">
              <div>
                <span className="muted">Input</span>
                <pre>{sample.stdin}</pre>
              </div>
              <div>
                <span className="muted">Expected output</span>
                <pre>{sample.expected_stdout}</pre>
              </div>
            </div>
            {sample.explanation ? <p className="muted">{sample.explanation}</p> : null}
            <button type="button" onClick={() => runtime.setStdin(question.id, sample.stdin)}>
              Use as input
            </button>
          </section>
        ))}
      </article>
    </aside>
  );
}

function OutputPanel(props: {
  runtime: ExamRuntime;
  state: ExamState;
  question: PaperQuestion;
  stdinRef: React.RefObject<HTMLTextAreaElement | null>;
  locked: boolean;
}) {
  const { runtime, state, question } = props;
  const job = state.job;
  const status = useMemo(() => describeJob(state), [state]);
  return (
    <section className="output" aria-label="Input and results">
      <div className="output-input">
        <label htmlFor="stdin">Standard input</label>
        <textarea
          id="stdin"
          ref={props.stdinRef}
          value={state.stdin[question.id] ?? ''}
          onChange={(e) => runtime.setStdin(question.id, e.target.value)}
          spellCheck={false}
          readOnly={props.locked}
          data-testid="stdin"
        />
      </div>
      <div className="output-result" aria-live="polite">
        <p className={`run-status run-${status.tone}`} data-testid="run-status">
          {status.text}
        </p>
        {state.jobError ? (
          <p className="banner banner-error" role="alert" data-testid="job-error">
            {state.jobError}
          </p>
        ) : null}
        {job?.compile.diagnostics ? (
          <>
            <h3>Compiler messages{job.compile.warning_count ? ` (${job.compile.warning_count} warning${job.compile.warning_count === 1 ? '' : 's'})` : ''}</h3>
            <pre className="diagnostics" data-testid="diagnostics">
              {job.compile.diagnostics}
            </pre>
          </>
        ) : null}
        {job && job.kind === 'RUN'
          ? job.results.map((result) => (
              <div key={result.position}>
                <h3>Program output</h3>
                <pre data-testid="stdout">{result.stdout || '(no output)'}</pre>
                {result.output_truncated ? <p className="muted">The output was cut off at the limit.</p> : null}
                {result.stderr ? (
                  <>
                    <h3>Error output</h3>
                    <pre data-testid="stderr">{result.stderr}</pre>
                  </>
                ) : null}
                <p className="muted">
                  {result.exit_code !== null ? `Exit code ${result.exit_code}. ` : ''}
                  {result.cpu_time_ms !== null ? `CPU ${result.cpu_time_ms} ms. ` : ''}
                  {result.memory_kb !== null ? `Memory ${Math.round(result.memory_kb / 1024)} MB.` : ''}
                </p>
              </div>
            ))
          : null}
        {job && job.kind === 'SAMPLE_TESTS' && job.results.length > 0 ? (
          <table className="tests" data-testid="sample-results">
            <caption>Sample test results</caption>
            <thead>
              <tr>
                <th scope="col">Test</th>
                <th scope="col">Result</th>
                <th scope="col">Input</th>
                <th scope="col">Expected</th>
                <th scope="col">Your output</th>
              </tr>
            </thead>
            <tbody>
              {job.results.map((result, index) => (
                <tr key={result.position}>
                  <th scope="row">{index + 1}</th>
                  <td>{result.outcome !== 'SUCCESS' ? RUN_LABEL[result.outcome] : result.passed ? '✓ Passed' : '✕ Wrong output'}</td>
                  <td>
                    <pre>{result.stdin}</pre>
                  </td>
                  <td>
                    <pre>{result.expected_stdout}</pre>
                  </td>
                  <td>
                    <pre>{result.stdout}</pre>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </section>
  );
}

function describeJob(state: ExamState): { text: string; tone: 'idle' | 'busy' | 'ok' | 'bad' } {
  const job = state.job;
  if (!job) return { text: state.jobBusy ? 'Saving and sending to the compile service' : 'Nothing has been run yet.', tone: state.jobBusy ? 'busy' : 'idle' };
  if (job.status === 'QUEUED') return { text: job.queue_position ? `Waiting in the queue (position ${job.queue_position})` : 'Waiting in the queue', tone: 'busy' };
  if (job.status === 'RUNNING') return { text: 'Compiling and running', tone: 'busy' };
  if (job.status === 'CANCELLED') return { text: 'Execution cancelled', tone: 'idle' };
  if (job.status === 'FAILED') return { text: job.error || 'Execution service unavailable', tone: 'bad' };
  const compiled = job.compile.outcome === 'SUCCESS' || job.compile.outcome === 'SUCCESS_WITH_WARNINGS';
  if (!compiled) return { text: COMPILE_LABEL[job.compile.outcome], tone: 'bad' };
  if (job.kind === 'COMPILE') return { text: COMPILE_LABEL[job.compile.outcome], tone: 'ok' };
  if (job.kind === 'SAMPLE_TESTS') {
    const passed = job.results.filter((r) => r.passed).length;
    return { text: `${passed} of ${job.results.length} sample tests passed`, tone: passed === job.results.length ? 'ok' : 'bad' };
  }
  const outcome = job.results[0]?.outcome ?? 'NOT_RUN';
  return { text: RUN_LABEL[outcome], tone: outcome === 'SUCCESS' ? 'ok' : 'bad' };
}

const TYPE_LABEL = {
  MANUAL: 'Submitted by you',
  AUTO_DEADLINE: 'Submitted automatically when time ended',
  POLICY_FINALIZED: 'Finalised under the examination policy',
  STAFF_FINALIZED: 'Finalised by examination staff',
  TECHNICAL_RECOVERY: 'Recovered by examination staff',
} as const;

function Finished({ app, state, runtime }: { app: AppController; state: ExamState; runtime: ExamRuntime }) {
  const finished = state.finished;
  const receipt = finished?.receipt ?? null;
  const [released, setReleased] = useState(false);
  const [showRecords, setShowRecords] = useState(false);
  useEffect(() => {
    // Make certain the window is released whatever path led here.
    void bridge()
      .leaveExamMode()
      .catch(() => undefined)
      .then(() => setReleased(true));
  }, []);
  return (
    <main className="entry entry-wide" data-testid="finished-screen">
      <section className="card" aria-labelledby="finished-title">
        <h1 id="finished-title">{receipt ? 'Submission received' : 'Your examination session has ended'}</h1>
        {receipt ? (
          <>
            <p className="banner banner-ok" role="status" data-testid="receipt-status">
              The server has confirmed your submission. {TYPE_LABEL[receipt.submission_type]}.
            </p>
            {receipt.finalization_reason && receipt.submission_type !== 'MANUAL' ? (
              <p className="banner banner-info">
                {receipt.finalization_reason} This decision is reviewed by a person. To contest it, open Session records below
                and record an objection, tell the invigilator, or use your institution&apos;s procedure.
              </p>
            ) : null}
            <dl className="identity">
              <dt>Receipt</dt>
              <dd className="mono" data-testid="receipt-code">
                {receipt.receipt_code}
              </dd>
              <dt>Submission</dt>
              <dd className="mono">{receipt.submission_id}</dd>
              <dt>Examination</dt>
              <dd>{receipt.examination.name}</dd>
              <dt>Name</dt>
              <dd>{receipt.student.name}</dd>
              <dt>Roll number</dt>
              <dd>{receipt.student.roll_number}</dd>
              <dt>Server time</dt>
              <dd>{new Date(receipt.submitted_at).toLocaleString()}</dd>
              <dt>Status</dt>
              <dd>{receipt.status.replace(/_/g, ' ').toLowerCase()}</dd>
            </dl>
            <table className="tests">
              <caption>Submitted questions</caption>
              <thead>
                <tr>
                  <th scope="col">Question</th>
                  <th scope="col">Answer</th>
                  <th scope="col">Size</th>
                  <th scope="col">Checksum (SHA-256)</th>
                </tr>
              </thead>
              <tbody>
                {receipt.questions.map((q) => (
                  <tr key={q.label}>
                    <th scope="row">
                      {q.label} {q.title}
                    </th>
                    <td>{q.answered ? 'Submitted' : 'Empty'}</td>
                    <td>{q.size_bytes} bytes</td>
                    <td className="mono">{q.sha256.slice(0, 16)}…</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : (
          <p className="banner banner-info" role="status">
            {finished?.reason || 'The examination has ended.'} No submission receipt is available for this session.
          </p>
        )}
        <p className="muted" data-testid="released">
          {released ? 'Examination mode has ended and monitoring has stopped. You can close the application.' : 'Ending examination mode'}
        </p>
        <div className="actions">
          <button type="button" className="primary" onClick={() => void app.quit()}>
            Quit
          </button>
          <button type="button" onClick={() => setShowRecords(true)} data-testid="open-records">
            Session records
          </button>
        </div>
      </section>
      {showRecords ? <SessionRecordsDialog source={runtime} onClose={() => setShowRecords(false)} /> : null}
    </main>
  );
}
