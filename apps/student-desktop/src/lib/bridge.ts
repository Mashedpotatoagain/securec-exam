import type { SecureCBridge } from '../../electron/channels';

/** The preload bridge. Throws a clear error if the page is opened outside the application. */
export function bridge(): SecureCBridge {
  const api = window.securec;
  if (!api) {
    throw new Error('SecureC Exam must be opened as the desktop application, not in a browser.');
  }
  return api;
}

export function hasBridge(): boolean {
  return typeof window !== 'undefined' && Boolean(window.securec);
}
