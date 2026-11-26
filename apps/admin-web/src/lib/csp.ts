/**
 * Build-time completion of the Content-Security-Policy `<meta>` in index.html.
 *
 * The policy is written out in index.html so it can be read and reviewed
 * there. Only the API origin, which is known when the portal is built, is
 * filled in here. This module is used by vite.config.ts and has no runtime
 * role in the browser.
 */

export const CONNECT_PLACEHOLDER = '__API_CONNECT_SRC__';

/**
 * Sources the page may connect to besides itself: the API origin over HTTP and
 * over WebSocket. Empty when the API is served from the portal's own origin,
 * where `'self'` already covers both.
 */
export function connectSources(apiBaseUrl: string): string {
  if (!apiBaseUrl) return '';
  const url = new URL(apiBaseUrl);
  if (url.protocol !== 'http:' && url.protocol !== 'https:') throw new Error(`VITE_API_BASE_URL must be an http or https URL, got "${apiBaseUrl}"`);
  const socket = `${url.protocol === 'https:' ? 'wss:' : 'ws:'}//${url.host}`;
  return `${url.origin} ${socket}`;
}

export interface CspOptions {
  apiBaseUrl: string;
  /**
   * True only for the development server, which needs inline scripts and
   * styles for hot module replacement. A production build never gets this.
   */
  development?: boolean;
  /** Origins of the development server's own WebSocket, for hot module replacement. */
  developmentSockets?: readonly string[];
}

/** Fill in every occurrence of the placeholder and tidy the spacing it leaves behind. */
export function applyContentSecurityPolicy(html: string, options: CspOptions): string {
  if (!html.includes(CONNECT_PLACEHOLDER)) throw new Error(`index.html no longer contains ${CONNECT_PLACEHOLDER}; the Content Security Policy would be incomplete`);
  const sources = connectSources(options.apiBaseUrl);
  let out = html.replaceAll(` ${CONNECT_PLACEHOLDER}`, sources ? ` ${sources}` : '');
  out = out.replaceAll(CONNECT_PLACEHOLDER, sources);
  if (options.development) {
    const sockets = (options.developmentSockets ?? []).join(' ');
    out = out
      .replace("script-src 'self'", "script-src 'self' 'unsafe-inline'")
      .replace("style-src 'self'", "style-src 'self' 'unsafe-inline'")
      .replace("connect-src 'self'", `connect-src 'self'${sockets ? ` ${sockets}` : ''}`);
  }
  return out;
}

/** The value of the policy's `content` attribute, for checks and tests. */
export function extractPolicy(html: string): string | null {
  const match = /<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"/i.exec(html);
  return match?.[1] ?? null;
}

/** A policy as a map from directive to its sources. */
export function parsePolicy(policy: string): Record<string, string[]> {
  const directives: Record<string, string[]> = {};
  for (const part of policy.split(';')) {
    const [name, ...sources] = part.trim().split(/\s+/);
    if (name) directives[name] = sources;
  }
  return directives;
}
