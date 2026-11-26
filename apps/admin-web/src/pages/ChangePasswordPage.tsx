import { useState, type FormEvent } from 'react';
import { Button } from '../components/Button';
import { ErrorNotice, Notice } from '../components/Feedback';
import { TextField } from '../components/Form';
import { useToast } from '../components/Toast';
import { useAction } from '../hooks/useAction';
import { useDocumentTitle } from '../hooks/useNow';
import { useAuth } from '../services/auth';

/**
 * Change the signed-in user's password.
 *
 * With `forced`, this is the only page available: an account created or reset
 * by an administrator holds a one-time password that must be replaced first.
 */
export function ChangePasswordPage({ forced = false }: { forced?: boolean }) {
  useDocumentTitle('Change password');
  const { changePassword, signOut, user } = useAuth();
  const notify = useToast();
  const action = useAction();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [touched, setTouched] = useState(false);

  const mismatch = confirm.length > 0 && next !== confirm;
  const unchanged = next.length > 0 && next === current;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!current || !next || next !== confirm || unchanged) return;
    const done = await action.run(async () => {
      await changePassword(current, next);
      return true;
    });
    if (done) {
      setCurrent('');
      setNext('');
      setConfirm('');
      setTouched(false);
      notify('Your password has been changed. Other sessions were signed out.');
    }
  }

  return (
    <div className={forced ? 'rounded-lg border border-line bg-surface p-5' : 'max-w-md'}>
      <h1 className="text-xl font-semibold text-ink">{forced ? 'Choose a new password' : 'Change password'}</h1>
      {forced ? (
        <Notice tone="warning" title="A new password is required" className="mt-3">
          {user?.email ? `${user.email} is` : 'This account is'} using a one-time password. Choose your own password to continue.
        </Notice>
      ) : (
        <p className="mt-1 text-sm text-ink-muted">Changing your password signs out your other sessions.</p>
      )}

      <form onSubmit={submit} className="mt-4 space-y-3" noValidate>
        <TextField
          label={forced ? 'One-time password' : 'Current password'}
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(event) => setCurrent(event.target.value)}
          error={touched && !current ? 'Enter your current password.' : undefined}
        />
        <TextField
          label="New password"
          type="password"
          autoComplete="new-password"
          required
          value={next}
          onChange={(event) => setNext(event.target.value)}
          hint="Use a long password that you do not use anywhere else. The server checks its strength."
          error={touched && !next ? 'Enter a new password.' : unchanged ? 'The new password must differ from the current one.' : undefined}
        />
        <TextField
          label="Repeat new password"
          type="password"
          autoComplete="new-password"
          required
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
          error={mismatch ? 'The two passwords do not match.' : touched && !confirm ? 'Repeat the new password.' : undefined}
        />
        <ErrorNotice error={action.error} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" busy={action.pending} busyLabel="Saving…">
            Change password
          </Button>
          {forced ? <Button onClick={() => void signOut()}>Sign out</Button> : null}
        </div>
      </form>
    </div>
  );
}
