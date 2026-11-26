/**
 * Sign-in state for the portal.
 *
 * Tokens are held by the token store (access token in memory, refresh token in
 * sessionStorage). This provider knows who is signed in, restores the session
 * after a reload, keeps the access token fresh while the tab is open, and
 * reacts when the server ends the session.
 */
import type { AuthConfig, TokenBundle, UserInfo } from '@securec/shared-types';
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { challengeFor, createState, createVerifier, sameString } from '../lib/pkce';
import { backend } from './api';
import { ApiError, buildQuery } from './apiClient';
import { apiUrl } from './config';
import { api, onSessionEnded, tokens } from './session';

export type AuthStatus = 'loading' | 'signed-out' | 'signed-in';

export interface AuthContextValue {
  status: AuthStatus;
  user: UserInfo | null;
  /** Sign-in methods the server offers; null until loaded or if the server cannot be reached. */
  config: AuthConfig | null;
  /** Why the user was signed out, to show on the sign-in page. */
  notice: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  startInstitutionalSignIn: () => Promise<void>;
  completeInstitutionalSignIn: (code: string, state: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}

/** For tests and stories: provide a ready-made auth value. */
export const AuthContextProvider = AuthContext.Provider;

const OIDC_KEY = 'securec.admin.oidc';
/** Refresh this long before the access token expires, so sockets never see a stale token. */
const REFRESH_LEAD_MS = 60_000;

interface PendingOidc {
  verifier: string;
  state: string;
}

function readPendingOidc(): PendingOidc | null {
  try {
    const raw = window.sessionStorage.getItem(OIDC_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<PendingOidc>;
    return typeof parsed.verifier === 'string' && typeof parsed.state === 'string' ? { verifier: parsed.verifier, state: parsed.state } : null;
  } catch {
    return null;
  }
}

function clearPendingOidc(): void {
  try {
    window.sessionStorage.removeItem(OIDC_KEY);
  } catch {
    // Nothing stored.
  }
}

/** A hand-off code is single-use: remember the exchange so a re-rendered callback page does not redeem it twice. */
const exchanges = new Map<string, Promise<TokenBundle>>();

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [user, setUser] = useState<UserInfo | null>(null);
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const accept = useCallback((bundle: TokenBundle) => {
    tokens.set(bundle);
    setUser(bundle.user);
    setNotice(null);
    setStatus('signed-in');
  }, []);

  // Restore the session after a reload: the refresh token survives in sessionStorage.
  useEffect(() => {
    let cancelled = false;
    if (!tokens.getRefreshToken()) {
      setStatus('signed-out');
      return undefined;
    }
    backend.me().then(
      (me) => {
        if (cancelled) return;
        setUser(me);
        setStatus('signed-in');
      },
      (error: unknown) => {
        if (cancelled) return;
        // A refused refresh token has already cleared the store. A network
        // failure leaves it in place, so a reload can try again.
        setStatus('signed-out');
        if (error instanceof ApiError && error.status !== 401) setNotice(error.message);
      },
    );
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    backend.authConfig(controller.signal).then(
      (value) => setConfig(value),
      () => undefined,
    );
    return () => controller.abort();
  }, []);

  // The server ended the session: refresh refused, account disabled.
  useEffect(
    () =>
      onSessionEnded((reason) => {
        setUser(null);
        setStatus('signed-out');
        setNotice(reason.message);
      }),
    [],
  );

  // Refresh shortly before the access token expires, for as long as the tab stays signed in.
  useEffect(() => {
    if (status !== 'signed-in') return undefined;
    let timer: number | undefined;
    const schedule = () => {
      window.clearTimeout(timer);
      const expiry = tokens.getAccessExpiry();
      if (!expiry) return;
      const delay = Math.max(5_000, expiry - Date.now() - REFRESH_LEAD_MS);
      timer = window.setTimeout(() => {
        api.refresh().catch(() => undefined);
      }, delay);
    };
    schedule();
    const unsubscribe = tokens.subscribe(schedule);
    return () => {
      window.clearTimeout(timer);
      unsubscribe();
    };
  }, [status]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      accept(await backend.login(email.trim(), password));
    },
    [accept],
  );

  const signOut = useCallback(async () => {
    const refreshToken = tokens.getRefreshToken();
    tokens.clear();
    setUser(null);
    setNotice(null);
    setStatus('signed-out');
    if (refreshToken) {
      // Revoke on the server too; the local sign-out does not depend on it.
      await backend.logout(refreshToken).catch(() => undefined);
    }
  }, []);

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string) => {
      // The server revokes every other session and returns a fresh pair.
      accept(await backend.changePassword(currentPassword, newPassword));
    },
    [accept],
  );

  const startInstitutionalSignIn = useCallback(async () => {
    const verifier = createVerifier();
    const state = createState();
    const challenge = await challengeFor(verifier);
    window.sessionStorage.setItem(OIDC_KEY, JSON.stringify({ verifier, state } satisfies PendingOidc));
    const query = buildQuery({
      client: 'web',
      redirect_uri: `${window.location.origin}/auth/callback`,
      code_challenge: challenge,
      state,
    });
    window.location.assign(`${apiUrl('/auth/oidc/start')}${query}`);
  }, []);

  const completeInstitutionalSignIn = useCallback(
    async (code: string, state: string) => {
      let exchange = exchanges.get(code);
      if (!exchange) {
        const pending = readPendingOidc();
        clearPendingOidc();
        if (!pending || !sameString(pending.state, state)) {
          throw new ApiError(400, 'OIDC_STATE_MISMATCH', 'This sign-in did not start in this browser tab. Please start again.');
        }
        exchange = backend.oidcExchange(code, pending.verifier);
        exchanges.set(code, exchange);
      }
      accept(await exchange);
    },
    [accept],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, config, notice, signIn, signOut, changePassword, startInstitutionalSignIn, completeInstitutionalSignIn }),
    [status, user, config, notice, signIn, signOut, changePassword, startInstitutionalSignIn, completeInstitutionalSignIn],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
