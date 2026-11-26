/**
 * Institutional sign-in for the desktop client (RFC 8252 loopback redirect).
 *
 * The identity provider's pages are shown in the system browser, never inside
 * this application. A short-lived listener on 127.0.0.1 receives the one-time
 * hand-off code from the examination server. The code is useless without the
 * PKCE verifier, which never leaves this process until the exchange.
 *
 * STATUS: exercised against the backend's fake identity provider in tests of
 * the server side. The desktop half (browser launch and loopback listener) has
 * not been exercised against a real provider.
 */

import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';
import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';

const TIMEOUT_MS = 5 * 60 * 1000;

const DONE_PAGE =
  '<!doctype html><meta charset="utf-8"><title>SecureC Exam</title>' +
  '<body style="font-family:system-ui,sans-serif;margin:3rem;max-width:36rem">' +
  '<h1>Sign-in complete</h1><p>You can close this tab and return to SecureC Exam.</p></body>';
const FAILED_PAGE = DONE_PAGE.replace('Sign-in complete', 'Sign-in was not completed').replace(
  'You can close this tab and return to SecureC Exam.',
  'Return to SecureC Exam and try again.',
);

function base64url(data: Buffer): string {
  return data.toString('base64url');
}

export function pkcePair(): { verifier: string; challenge: string } {
  const verifier = base64url(randomBytes(48));
  const challenge = base64url(createHash('sha256').update(verifier, 'ascii').digest());
  return { verifier, challenge };
}

export interface OidcResult {
  code: string;
  codeVerifier: string;
}

/**
 * Run the browser sign-in. `openExternal` is called with exactly one URL, on the
 * examination server's own origin.
 */
export function runDesktopOidc(serverOrigin: string, openExternal: (url: string) => Promise<void>): Promise<OidcResult> {
  return new Promise((resolve, reject) => {
    const { verifier, challenge } = pkcePair();
    const state = base64url(randomBytes(24));
    let server: Server | null = null;
    let settled = false;

    const finish = (error: Error | null, result?: OidcResult) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      server?.close();
      if (error) reject(error);
      else resolve(result as OidcResult);
    };
    const timer = setTimeout(() => finish(new Error('Sign-in timed out. Try again.')), TIMEOUT_MS);

    server = createServer((request, response) => {
      const url = new URL(request.url ?? '/', 'http://127.0.0.1');
      const headers = { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer' };
      if (request.method !== 'GET' || url.pathname !== '/callback') {
        response.writeHead(404, headers).end('Not found');
        return;
      }
      const returned = Buffer.from(url.searchParams.get('state') ?? '');
      const expected = Buffer.from(state);
      const code = url.searchParams.get('code') ?? '';
      const stateOk = returned.length === expected.length && timingSafeEqual(returned, expected);
      if (!stateOk || !/^[A-Za-z0-9_-]{20,200}$/.test(code)) {
        response.writeHead(400, headers).end(FAILED_PAGE);
        finish(new Error('Sign-in was not completed.'));
        return;
      }
      response.writeHead(200, headers).end(DONE_PAGE);
      finish(null, { code, codeVerifier: verifier });
    });
    server.on('error', () => finish(new Error('Could not start the sign-in listener.')));
    // Port 0: the operating system picks a free port. Bound to loopback only.
    server.listen(0, '127.0.0.1', () => {
      const port = (server?.address() as AddressInfo).port;
      const target = new URL('/api/v1/auth/oidc/start', serverOrigin);
      target.searchParams.set('client', 'desktop');
      target.searchParams.set('redirect_uri', `http://127.0.0.1:${port}/callback`);
      target.searchParams.set('code_challenge', challenge);
      target.searchParams.set('state', state);
      if (target.origin !== new URL(serverOrigin).origin) {
        finish(new Error('Invalid server address.'));
        return;
      }
      openExternal(target.toString()).catch(() => finish(new Error('Could not open the browser for sign-in.')));
    });
  });
}
