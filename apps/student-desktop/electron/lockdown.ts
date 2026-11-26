/**
 * Application lock-down: what the window may load, request, open and ask for.
 *
 * These restrictions apply to this application only. Nothing here touches the
 * operating system's network stack, other applications, or any setting that
 * outlives the process.
 */

import { readFile } from 'node:fs/promises';
import path from 'node:path';

import type { Session, WebContents } from 'electron';
import { protocol } from 'electron';

import { isSameOrigin } from '@securec/shared-validation';

export const APP_SCHEME = 'app';
export const APP_HOST = 'securec';
export const APP_ORIGIN = `${APP_SCHEME}://${APP_HOST}`;

export interface LockdownContext {
  /** Directory holding the built renderer (index.html and assets). */
  rendererDir: string;
  /** Vite development server origin, or '' in a packaged build. */
  devServerOrigin: string;
  /** Current examination server origin, or ''. */
  serverOrigin: () => string;
  /**
   * Origin of a server address the main process is verifying at this moment, or ''. It is not
   * the examination server yet. Only its health check, made by the main process, is admitted.
   */
  pendingServerOrigin?: () => string;
  isPackaged: boolean;
  /** Automated tests only: when it returns true, requests to the server are cancelled to imitate an outage. */
  simulateOutage?: () => boolean;
}

/** Must be called before the application is ready. */
export function registerAppScheme(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: APP_SCHEME,
      privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true },
    },
  ]);
}

export function contentSecurityPolicy(serverOrigin: string): string {
  const connect = ["'self'"];
  if (serverOrigin) {
    connect.push(serverOrigin, serverOrigin.replace(/^http/, 'ws'));
  }
  return [
    "default-src 'none'",
    "script-src 'self'",
    // The editor injects style elements at run time.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self' data:",
    `connect-src ${connect.join(' ')}`,
    "worker-src 'self' blob:",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
    "object-src 'none'",
  ].join('; ');
}

const MIME: Record<string, string> = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.map': 'application/json; charset=utf-8',
};

/** Resolve a request path inside the renderer directory, or null if it escapes it. */
export function resolveRendererPath(rendererDir: string, requestPath: string): string | null {
  let decoded: string;
  try {
    decoded = decodeURIComponent(requestPath);
  } catch {
    return null;
  }
  if (decoded.includes('\0')) return null;
  const relative = decoded.replace(/^\/+/, '') || 'index.html';
  const root = path.resolve(rendererDir);
  const resolved = path.resolve(root, relative);
  if (resolved !== root && !resolved.startsWith(root + path.sep)) return null;
  return resolved;
}

/** Serve the bundled renderer from `app://securec/` with security headers. */
export function registerAppProtocol(context: LockdownContext): void {
  protocol.handle(APP_SCHEME, async (request) => {
    const url = new URL(request.url);
    if (url.host !== APP_HOST || request.method !== 'GET') {
      return new Response('Not found', { status: 404 });
    }
    const file = resolveRendererPath(context.rendererDir, url.pathname);
    if (!file) return new Response('Not found', { status: 404 });
    try {
      // Read from disk directly: the bundled page is not fetched through the network stack,
      // so the request allow-list below never has to admit file: URLs.
      const body = await readFile(file);
      const headers = new Headers({
        'Content-Type': MIME[path.extname(file).toLowerCase()] ?? 'application/octet-stream',
        'X-Content-Type-Options': 'nosniff',
        'Referrer-Policy': 'no-referrer',
        'Cache-Control': 'no-store',
      });
      if (file.endsWith('.html')) {
        headers.set('Content-Security-Policy', contentSecurityPolicy(context.serverOrigin()));
      }
      return new Response(new Uint8Array(body), { status: 200, headers });
    } catch {
      return new Response('Not found', { status: 404 });
    }
  });
}

/** Decide whether this application may make a request to `url`. */
export function isRequestAllowed(url: string, context: Pick<LockdownContext, 'devServerOrigin' | 'serverOrigin' | 'isPackaged'>): boolean {
  if (url.startsWith(`${APP_ORIGIN}/`) || url === APP_ORIGIN) return true;
  if (url.startsWith(`blob:${APP_ORIGIN}/`)) return true;
  if (url.startsWith('data:')) return true;
  if (!context.isPackaged) {
    if (url.startsWith('devtools://')) return true;
    if (context.devServerOrigin && (isSameOrigin(url, context.devServerOrigin) || url.startsWith(`blob:${context.devServerOrigin}/`))) {
      return true;
    }
  }
  const server = context.serverOrigin();
  return Boolean(server) && isSameOrigin(url, server);
}

/** The one request the main process makes to a server address before accepting it. */
export const SERVER_HEALTH_PATH = '/api/v1/health';

/**
 * Whether `url` is the health check of the address being verified, asked by the main process.
 *
 * Requests the main process makes with `net.fetch` pass through the same filter as the page's.
 * An address that is still being verified is not the configured server, so without this the
 * application would cancel its own check and no address could ever be accepted. The exception is
 * as narrow as the need: that origin, that path, no query, and never a request from a page.
 */
export function isPendingServerCheck(url: string, fromPage: boolean, pendingOrigin: string): boolean {
  if (fromPage || !pendingOrigin) return false;
  return url === `${pendingOrigin}${SERVER_HEALTH_PATH}`;
}

export function applySessionLockdown(session: Session, context: LockdownContext): void {
  // Requests to anywhere but the application itself and the examination server are cancelled.
  session.webRequest.onBeforeRequest((details, callback) => {
    const outage = Boolean(context.simulateOutage?.()) && !details.url.startsWith(`${APP_ORIGIN}/`);
    const allowed =
      isRequestAllowed(details.url, context) ||
      // A request from a page carries the identifier of its window; one from the main process does not.
      isPendingServerCheck(details.url, details.webContentsId !== undefined, context.pendingServerOrigin?.() ?? '');
    callback({ cancel: outage || !allowed });
  });
  // No camera, microphone, screen capture, clipboard-read, notifications, or any other permission.
  session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  session.setPermissionCheckHandler(() => false);
  session.setDevicePermissionHandler(() => false);
  session.setDisplayMediaRequestHandler((_request, callback) => callback({}));
  session.on('will-download', (event) => event.preventDefault());
}

/** Keys that are never useful in this application and are swallowed everywhere. */
function isBlockedShortcut(input: Electron.Input, isPackaged: boolean): boolean {
  if (input.type !== 'keyDown') return false;
  const key = input.key.toLowerCase();
  const mod = input.control || input.meta;
  if (key === 'f5' || (mod && key === 'r')) return true; // reload
  if (mod && (key === 'p' || key === 'o' || key === 'n' || key === 'w' || key === 't' || key === 'u')) return true;
  if (mod && (key === '+' || key === '=' || key === '-' || key === '0')) return true; // browser zoom; the app has its own control
  if (key === 'f11') return true;
  if (isPackaged) {
    if (key === 'f12') return true;
    if (mod && input.shift && (key === 'i' || key === 'j' || key === 'c')) return true;
  }
  return false;
}

export function hardenWebContents(contents: WebContents, context: LockdownContext): void {
  const isAppUrl = (url: string) =>
    url.startsWith(`${APP_ORIGIN}/`) || (!context.isPackaged && Boolean(context.devServerOrigin) && isSameOrigin(url, context.devServerOrigin));

  contents.on('will-navigate', (event, url) => {
    if (!isAppUrl(url)) event.preventDefault();
  });
  contents.on('will-redirect', (event, url) => {
    if (!isAppUrl(url)) event.preventDefault();
  });
  contents.on('will-frame-navigate', (event) => {
    if (!isAppUrl(event.url)) event.preventDefault();
  });
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.on('will-attach-webview', (event) => event.preventDefault());
  contents.on('before-input-event', (event, input) => {
    if (isBlockedShortcut(input, context.isPackaged)) event.preventDefault();
  });
  if (context.isPackaged) {
    contents.on('devtools-opened', () => contents.closeDevTools());
  }
}
