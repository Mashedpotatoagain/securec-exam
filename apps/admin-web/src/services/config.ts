/** Where the API lives. */

export const API_PREFIX = '/api/v1';
export const DEV_API_BASE_URL = 'http://127.0.0.1:8000';

/**
 * `VITE_API_BASE_URL` when set; otherwise the local backend during development
 * and the portal's own origin (an empty string) in a production build.
 */
export function resolveApiBaseUrl(configured: string | undefined, development: boolean): string {
  const value = configured ?? (development ? DEV_API_BASE_URL : '');
  return value.trim().replace(/\/+$/, '');
}

export const API_BASE_URL = resolveApiBaseUrl(
  import.meta.env.VITE_API_BASE_URL as string | undefined,
  Boolean(import.meta.env.DEV),
);

/** Absolute or origin-relative URL of an API path such as `/exams`. */
export function apiUrl(path: string, baseUrl: string = API_BASE_URL): string {
  return `${baseUrl}${API_PREFIX}${path}`;
}

/** WebSocket URL of an API path. The scheme follows the API's: https becomes wss. */
export function socketUrl(path: string, baseUrl: string = API_BASE_URL, pageOrigin: string = window.location.origin): string {
  const url = new URL(`${API_PREFIX}${path}`, baseUrl || pageOrigin);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return url.toString();
}
