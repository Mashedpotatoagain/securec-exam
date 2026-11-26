import { useEffect, useState } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { ErrorNotice, Loading } from '../components/Feedback';
import { useDocumentTitle } from '../hooks/useNow';
import { ApiError } from '../services/apiClient';
import { useAuth } from '../services/auth';

/** Landing page of institutional sign-in: redeems the one-time code with the PKCE verifier kept in this tab. */
export function AuthCallbackPage() {
  useDocumentTitle('Completing sign-in');
  const { status, completeInstitutionalSignIn } = useAuth();
  const [params] = useSearchParams();
  const [error, setError] = useState<unknown>(null);
  const code = params.get('code') ?? '';
  const state = params.get('state') ?? '';

  useEffect(() => {
    let cancelled = false;
    // Take the one-time code out of the address bar and the history entry.
    window.history.replaceState(window.history.state, '', '/auth/callback');
    if (!code || !state) {
      setError(new ApiError(400, 'OIDC_CALLBACK_INVALID', 'The sign-in response was incomplete. Please start again.'));
      return undefined;
    }
    completeInstitutionalSignIn(code, state).catch((reason: unknown) => {
      if (!cancelled) setError(reason);
    });
    return () => {
      cancelled = true;
    };
    // Runs once for the code this page was opened with.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (status === 'signed-in') return <Navigate to="/exams" replace />;

  return (
    <div className="rounded-lg border border-line bg-surface p-5">
      <h1 className="mb-3 text-xl font-semibold">Completing sign-in</h1>
      {error ? (
        <>
          <ErrorNotice error={error} />
          <p className="mt-3">
            <Link to="/signin">Back to sign in</Link>
          </p>
        </>
      ) : (
        <Loading label="Checking your sign-in…" />
      )}
    </div>
  );
}
