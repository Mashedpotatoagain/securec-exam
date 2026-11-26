/**
 * Where the tokens live.
 *
 * The access token is kept in memory only: it is gone when the tab closes and
 * script injected into another page cannot read it from storage. The refresh
 * token is kept in `sessionStorage` so a reload does not sign the user out; it
 * is single-use and rotated by the server on every refresh.
 */
import type { TokenBundle } from '@securec/shared-types';

export const REFRESH_TOKEN_KEY = 'securec.admin.refresh';

type TokenStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
type Listener = (accessToken: string | null) => void;

export type TokenFields = Pick<TokenBundle, 'access_token' | 'refresh_token' | 'access_expires_at'>;

export class TokenStore {
  private accessToken: string | null = null;
  private accessExpiresAt: number | null = null;
  private memoryRefreshToken: string | null = null;
  private readonly listeners = new Set<Listener>();

  constructor(
    private readonly storage: TokenStorage | null,
    private readonly key: string = REFRESH_TOKEN_KEY,
  ) {}

  getAccessToken(): string | null {
    return this.accessToken;
  }

  /** Expiry of the access token as epoch milliseconds, when known. */
  getAccessExpiry(): number | null {
    return this.accessExpiresAt;
  }

  getRefreshToken(): string | null {
    try {
      return this.storage?.getItem(this.key) ?? this.memoryRefreshToken;
    } catch {
      // Storage can be blocked by browser settings; fall back to memory.
      return this.memoryRefreshToken;
    }
  }

  set(tokens: TokenFields): void {
    this.accessToken = tokens.access_token;
    const expiry = Date.parse(tokens.access_expires_at);
    this.accessExpiresAt = Number.isNaN(expiry) ? null : expiry;
    this.memoryRefreshToken = tokens.refresh_token;
    try {
      this.storage?.setItem(this.key, tokens.refresh_token);
    } catch {
      // Kept in memory above.
    }
    this.notify();
  }

  clear(): void {
    const had = this.accessToken !== null;
    this.accessToken = null;
    this.accessExpiresAt = null;
    this.memoryRefreshToken = null;
    try {
      this.storage?.removeItem(this.key);
    } catch {
      // Nothing to remove.
    }
    if (had) this.notify();
  }

  /** Called with the new access token after every sign-in, refresh and sign-out. */
  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private notify(): void {
    for (const listener of [...this.listeners]) listener(this.accessToken);
  }
}
