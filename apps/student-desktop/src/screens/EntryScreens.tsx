import type { PreflightCheckResult, SessionView } from '@securec/shared-types';
import { type FormEvent, useState } from 'react';

import type { AppController, AppState } from '../app/controller';

interface ScreenProps {
  app: AppController;
  state: AppState;
}

function Shell({ title, children, state, wide }: { title: string; children: React.ReactNode; state: AppState; wide?: boolean }) {
  return (
    <main className={`entry ${wide ? 'entry-wide' : ''}`}>
      <header className="entry-header">
        <span className="brand">SecureC Exam</span>
        {state.info ? <span className="muted">Version {state.info.version}</span> : null}
      </header>
      <section className="card" aria-labelledby="screen-title">
        <h1 id="screen-title">{title}</h1>
        {state.notice ? (
          <p className="banner banner-info" role="status">
            {state.notice}
          </p>
        ) : null}
        {state.error ? (
          <p className="banner banner-error" role="alert" data-testid="error">
            {state.error}
          </p>
        ) : null}
        {children}
      </section>
    </main>
  );
}

export function ServerScreen({ app, state }: ScreenProps) {
  const [url, setUrl] = useState('');
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void app.setServer(url);
  };
  return (
    <Shell title="Examination server" state={state}>
      <p>Enter the server address your institution gave you. It is checked before anything is sent to it.</p>
      <form onSubmit={submit}>
        <label htmlFor="server-url">Server address</label>
        <input
          id="server-url"
          type="url"
          inputMode="url"
          placeholder="https://exam.example.edu"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          autoFocus
          required
          spellCheck={false}
        />
        <div className="actions">
          <button type="submit" className="primary" disabled={state.busy || !url.trim()}>
            {state.busy ? 'Checking' : 'Connect'}
          </button>
        </div>
      </form>
    </Shell>
  );
}

export function LoginScreen({ app, state }: ScreenProps) {
  const [identifier, setIdentifier] = useState('');
  const [credential, setCredential] = useState('');
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void app.signInWithCredential(identifier, credential);
  };
  const oidc = state.authConfig?.oidc_enabled;
  return (
    <Shell title="Sign in" state={state}>
      {state.authConfig ? <p className="muted">{state.authConfig.institution}</p> : null}
      {oidc ? (
        <>
          <button type="button" className="primary block" disabled={state.busy} onClick={() => void app.signInWithInstitution()}>
            Sign in with {state.authConfig?.oidc_provider_name}
          </button>
          <p className="muted">Your browser opens for the institutional sign-in, then you return here.</p>
          <p className="divider">or use an examination credential</p>
        </>
      ) : null}
      <form onSubmit={submit}>
        <label htmlFor="identifier">Roll number or institutional email</label>
        <input id="identifier" value={identifier} onChange={(e) => setIdentifier(e.target.value)} autoFocus={!oidc} autoComplete="off" spellCheck={false} required />
        <label htmlFor="credential">Examination credential</label>
        <input
          id="credential"
          value={credential}
          onChange={(e) => setCredential(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          required
          aria-describedby="credential-help"
        />
        <p id="credential-help" className="muted">
          The one-time credential given to you by the invigilator, for example ABCD-EFGH-JKLM.
        </p>
        <div className="actions">
          <button type="submit" className="primary" disabled={state.busy || !identifier.trim() || !credential.trim()}>
            {state.busy ? 'Signing in' : 'Sign in'}
          </button>
          <button type="button" onClick={() => void app.quit()}>
            Quit
          </button>
        </div>
      </form>
    </Shell>
  );
}

export function AccessCodeScreen({ app, state }: ScreenProps) {
  const [code, setCode] = useState('');
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void app.join(code);
  };
  const profile = state.user?.profile;
  return (
    <Shell title="Join an examination" state={state}>
      <dl className="identity">
        <dt>Name</dt>
        <dd>{state.user?.full_name}</dd>
        <dt>Roll number</dt>
        <dd>{profile?.roll_number ?? ''}</dd>
        <dt>Email</dt>
        <dd>{state.user?.email}</dd>
      </dl>
      <p className="muted">These details come from the examination roster and cannot be changed here. If they are wrong, tell an invigilator now.</p>
      <form onSubmit={submit}>
        <label htmlFor="access-code">Examination access code</label>
        <input
          id="access-code"
          className="code-input"
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          autoFocus
          autoComplete="off"
          spellCheck={false}
          maxLength={32}
          required
        />
        <div className="actions">
          <button type="submit" className="primary" disabled={state.busy || code.trim().length < 4}>
            {state.busy ? 'Joining' : 'Join'}
          </button>
          <button type="button" onClick={() => void app.quit()}>
            Quit
          </button>
        </div>
      </form>
    </Shell>
  );
}

const OUTCOME_LABEL: Record<PreflightCheckResult['outcome'], string> = {
  PASS: 'Passed',
  WARN: 'Warning',
  FAIL: 'Action needed',
  UNVERIFIED: 'Could not be verified',
  WAIVED: 'Exception granted',
};
const OUTCOME_SYMBOL: Record<PreflightCheckResult['outcome'], string> = { PASS: '✓', WARN: '!', FAIL: '✕', UNVERIFIED: '?', WAIVED: '✓' };

export function PreflightScreen({ app, state }: ScreenProps) {
  // The controller starts the checks when this screen is entered.
  const result = state.preflight;
  const failed = result?.checks.filter((c) => c.outcome === 'FAIL') ?? [];
  return (
    <Shell title="System checks" state={state} wide>
      <p>
        These checks confirm that this computer can run the examination. Each one says what was found; a check that could not
        be verified is shown as such and is never counted as passed.
      </p>
      {state.busy && !result ? <p role="status">Running checks</p> : null}
      {result ? (
        <>
          <p className={`banner ${result.passed ? 'banner-ok' : 'banner-error'}`} role="status" data-testid="preflight-summary">
            {result.passed
              ? 'All mandatory checks passed. You can continue.'
              : `${failed.length} mandatory check${failed.length === 1 ? '' : 's'} need${failed.length === 1 ? 's' : ''} attention before you can enter.`}
          </p>
          <ul className="checks">
            {result.checks.map((check) => (
              <li key={check.key} className={`check check-${check.outcome.toLowerCase()}`} data-testid={`check-${check.key}`}>
                <span className="check-symbol" aria-hidden="true">
                  {OUTCOME_SYMBOL[check.outcome]}
                </span>
                <div>
                  <strong>{check.title}</strong>{' '}
                  <span className="tag">{OUTCOME_LABEL[check.outcome]}</span>{' '}
                  <span className="tag tag-muted">{check.mandatory ? 'Mandatory' : 'Advisory'}</span>
                  <p className="muted">{check.detail || check.explanation}</p>
                  {check.remediation ? <p className="remediation">{check.remediation}</p> : null}
                </div>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      <div className="actions">
        <button type="button" className="primary" disabled={state.busy || !result?.passed} onClick={() => app.proceedToNotice()}>
          Continue
        </button>
        <button type="button" disabled={state.busy} onClick={() => void app.runPreflight()}>
          {state.busy ? 'Running checks' : 'Run checks again'}
        </button>
        <button type="button" onClick={() => void app.requestPreflightHelp()}>
          Request assistance
        </button>
      </div>
    </Shell>
  );
}

export function NoticeScreen({ app, state }: ScreenProps) {
  const [agreed, setAgreed] = useState(false);
  const session = state.session as SessionView;
  const policy = session.policy;
  return (
    <Shell title="Examination and monitoring notice" state={state} wide>
      <p>
        <strong>{session.examination.name}</strong>. Read this before you enter. Monitoring starts when you enter the examination
        and stops when your session ends.
      </p>
      <div className="notice" tabIndex={0} aria-label="Examination and monitoring notice">
        <h2>What is recorded</h2>
        <ul>
          <li>Your identity from the examination roster, and the operating system and version of this application.</li>
          <li>The code you write in this application, saved every few seconds, and the results of compiling and running it.</li>
          <li>Whether this application is connected, which question is open, and how long the editor has been in use.</li>
          <li>
            When the examination window loses focus, and what kind of thing took focus (a system dialog, an assistive tool,
            another application).
            {policy.record_foreground_process
              ? ' If another application takes focus, the name of that application is recorded. Window titles and contents are not.'
              : ' The name of the other application is not recorded.'}
          </li>
          <li>Attempts to paste or drop content into the editor: the fact, the time and the length. The pasted text itself is not read or stored.</li>
          <li>
            Whether a remote-access, screen-sharing or screen-capture application from the examination&apos;s prohibited list is
            running, whether this is a virtual machine, and how many displays are connected.
          </li>
        </ul>
        <h2>What is not recorded</h2>
        <ul>
          <li>No keystrokes are logged. No screenshots are taken. The camera and microphone are not used.</li>
          <li>Your files, browser history, messages and other applications are not examined. The clipboard is not read.</li>
          <li>The list of programs on your computer is not sent anywhere; only matches against the prohibited list are reported.</li>
          <li>
            No system setting is changed, no service or driver is installed, and nothing runs after you leave the examination.
            The application keeps two things in its own folder on this computer: its settings, and a copy of your answers so
            that they survive a crash. The copy is encrypted with your operating system&apos;s key store where one is available
            (the checks screen says so when it is not), and it is deleted once the server has confirmed your submission.
          </li>
        </ul>
        <h2>Why, and who can see it</h2>
        <p>
          The records exist to run a fair examination and to preserve your work. They are visible to the instructor and the
          invigilators assigned to this examination. Teaching assistants see submissions, not monitoring records. Every time a
          member of staff opens your code or an incident, that access is logged.
        </p>
        <h2>What happens if something is flagged</h2>
        <p>
          A flag is not a finding of misconduct. Depending on the examination&apos;s policy you may be warned, your session may be
          suspended for an invigilator to review, or, for a confirmed switch to another application under a strict policy, your
          examination may be finalised with the work saved so far. Every such decision is reviewed by a person, and you can
          contest it.
        </p>
        <h2>Retention, problems and objections</h2>
        <p>
          Records are kept for the periods your institution has set and then deleted; monitoring records are kept for a shorter
          time than submissions. If something goes wrong technically, use Request assistance or raise your hand. To contest a
          flag, open Session records (during the examination or on the final screen) and record an objection; it is stored
          with the incident for the person who reviews it. You can also tell the invigilator or use your institution&apos;s
          procedure.
        </p>
        {state.authConfig?.support_contact ? (
          <p data-testid="support-contact">
            <strong>Technical problems:</strong> {state.authConfig.support_contact}
          </p>
        ) : null}
        {state.authConfig?.contest_procedure ? (
          <p data-testid="contest-procedure">
            <strong>Your institution&apos;s procedure for contesting a flag:</strong> {state.authConfig.contest_procedure}
          </p>
        ) : null}
        {state.authConfig?.privacy_notice_url ? (
          <p>
            <strong>Your institution&apos;s privacy notice:</strong> <span className="mono">{state.authConfig.privacy_notice_url}</span>
            <br />
            This application cannot open web pages. Read the notice in a browser before the examination.
          </p>
        ) : null}
        <h2>Leaving</h2>
        <p>
          An Emergency exit button is always visible. It saves your work, releases the examination window immediately and
          requires an invigilator to let you back in.
        </p>
      </div>
      <label className="checkbox">
        <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} data-testid="agree" />
        <span>I have read this notice and the examination rules.</span>
      </label>
      <div className="actions">
        <button type="button" className="primary" disabled={!agreed || state.busy} onClick={() => void app.acknowledgeAndEnter()}>
          {state.busy ? 'Entering' : 'Enter waiting room'}
        </button>
        <button type="button" onClick={() => void app.quit()}>
          Quit
        </button>
      </div>
    </Shell>
  );
}

export function WaitingScreen({ app, state }: ScreenProps) {
  const session = state.session as SessionView;
  return (
    <Shell title="Waiting room" state={state}>
      <p role="status" aria-live="polite" data-testid="waiting-status">
        {session.exam_status === 'ACTIVE'
          ? 'The examination has started. Entry is closed for late arrivals; an invigilator must admit you.'
          : 'You are checked in. The examination will open here when the instructor starts it.'}
      </p>
      <dl className="identity">
        <dt>Examination</dt>
        <dd>{session.examination.name}</dd>
        <dt>Duration</dt>
        <dd>{session.examination.duration_minutes} minutes</dd>
        <dt>Name</dt>
        <dd>{session.student.name}</dd>
        <dt>Roll number</dt>
        <dd>{session.student.roll_number}</dd>
        <dt>Group</dt>
        <dd>{session.student.group || 'None'}</dd>
        <dt>Session</dt>
        <dd className="mono">{session.session_code}</dd>
      </dl>
      <p className="muted">Keep this window open. Questions are not available until the examination starts.</p>
      <div className="actions">
        <button type="button" onClick={() => void app.quit()}>
          Quit
        </button>
      </div>
    </Shell>
  );
}

export function LeftScreen({ app, state }: ScreenProps) {
  return (
    <Shell title="You have left the examination" state={state}>
      <p>
        Your work was saved and the examination window has been released. To continue the examination an invigilator must
        authorise you. Raise your hand.
      </p>
      <div className="actions">
        <button type="button" className="primary" disabled={state.busy} onClick={() => void app.requestReentry()}>
          Return to the examination
        </button>
        <button type="button" onClick={() => void app.quit()}>
          Quit the application
        </button>
      </div>
    </Shell>
  );
}

export function FatalScreen({ app, state }: ScreenProps) {
  return (
    <Shell title="SecureC Exam cannot continue" state={state}>
      <div className="actions">
        <button type="button" onClick={() => void app.quit()}>
          Quit
        </button>
      </div>
    </Shell>
  );
}
