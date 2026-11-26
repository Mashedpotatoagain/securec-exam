import { useState, type FormEvent } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { Button } from '../components/Button';
import { ErrorNotice, Notice } from '../components/Feedback';
import { TextField } from '../components/Form';
import { useAction } from '../hooks/useAction';
import { useDocumentTitle } from '../hooks/useNow';
import { useAuth } from '../services/auth';

/** Only return to a path inside this portal after signing in. */
function safeReturnPath(value: unknown): string {
  return typeof value === 'string' && value.startsWith('/') && !value.startsWith('//') && !value.startsWith('/signin') ? value : '/exams';
}

export function SignInPage() {
  useDocumentTitle('Sign in');
  const { status, config, notice, signIn, startInstitutionalSignIn } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const password_ = useAction();
  const institutional = useAction();

  if (status === 'signed-in') {
    return <Navigate to={safeReturnPath((location.state as { from?: unknown } | null)?.from)} replace />;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void password_.run(() => signIn(email, password));
  }

  return (
    <div className="rounded-lg border border-line bg-surface p-5 shadow-sm">
      <h1 className="text-xl font-semibold text-ink">Sign in to SecureC Exam</h1>
      <p className="mt-1 text-sm text-ink-muted">
        {config?.institution ? `${config.institution}. ` : ''}Instructor and invigilator portal.
      </p>

      {notice ? (
        <Notice tone="warning" role="status" title="You have been signed out" className="mt-4">
          {notice}
        </Notice>
      ) : null}

      <form onSubmit={submit} className="mt-4 space-y-3" noValidate>
        <TextField
          label="Email"
          type="email"
          name="email"
          autoComplete="username"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <TextField
          label="Password"
          type="password"
          name="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <ErrorNotice error={password_.error} />
        <Button type="submit" variant="primary" className="w-full" busy={password_.pending} busyLabel="Signing in…" disabled={!email.trim() || !password}>
          Sign in
        </Button>
      </form>

      {config?.oidc_enabled ? (
        <div className="mt-4 border-t border-line pt-4">
          <ErrorNotice error={institutional.error} className="mb-3" />
          <Button
            className="w-full"
            busy={institutional.pending}
            busyLabel="Redirecting…"
            onClick={() => void institutional.run(() => startInstitutionalSignIn())}
          >
            Sign in with {config.oidc_provider_name || 'your institution account'}
          </Button>
          <p className="mt-2 text-xs text-ink-muted">You will be taken to your institution's sign-in page and returned here.</p>
        </div>
      ) : null}
    </div>
  );
}
