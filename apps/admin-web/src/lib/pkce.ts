/**
 * PKCE (RFC 7636) helpers for institutional sign-in.
 *
 * The verifier never leaves the browser until the hand-off code is redeemed;
 * only its S256 challenge travels through the identity provider round trip.
 */

type RandomSource = Pick<Crypto, 'getRandomValues'>;
type DigestSource = { subtle: Pick<SubtleCrypto, 'digest'> };

export function base64UrlEncode(bytes: Uint8Array): string {
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** A verifier of 43 to 128 unreserved characters. 48 random bytes give 64 characters. */
export function createVerifier(byteLength = 48, source: RandomSource = globalThis.crypto): string {
  if (byteLength < 32 || byteLength > 96) throw new RangeError('A PKCE verifier needs 32 to 96 random bytes');
  const bytes = new Uint8Array(byteLength);
  source.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

export async function challengeFor(verifier: string, source: DigestSource = globalThis.crypto): Promise<string> {
  const digest = await source.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  return base64UrlEncode(new Uint8Array(digest));
}

export function createState(source: RandomSource = globalThis.crypto): string {
  const bytes = new Uint8Array(24);
  source.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

/** Constant-time comparison, so a wrong `state` cannot be probed by timing. */
export function sameString(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let difference = 0;
  for (let index = 0; index < a.length; index += 1) difference |= a.charCodeAt(index) ^ b.charCodeAt(index);
  return difference === 0;
}
