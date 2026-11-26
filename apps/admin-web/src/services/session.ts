/** The token store and API client shared by the whole portal. */
import { ApiClient, type ApiError } from './apiClient';
import { API_BASE_URL, API_PREFIX } from './config';
import { TokenStore } from './tokenStore';

function sessionStorageOrNull(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

type SignedOutListener = (reason: ApiError) => void;
const signedOutListeners = new Set<SignedOutListener>();

/** Told when the server ends the session (refresh refused, account disabled). */
export function onSessionEnded(listener: SignedOutListener): () => void {
  signedOutListeners.add(listener);
  return () => {
    signedOutListeners.delete(listener);
  };
}

export const tokens = new TokenStore(sessionStorageOrNull());

export const api = new ApiClient({
  baseUrl: `${API_BASE_URL}${API_PREFIX}`,
  tokens,
  onSignedOut: (reason) => {
    for (const listener of [...signedOutListeners]) listener(reason);
  },
});
