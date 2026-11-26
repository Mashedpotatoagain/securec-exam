import type { SecureCBridge } from '../electron/channels';

declare global {
  interface Window {
    /** Provided by the preload script. Absent when the page is opened outside the application. */
    securec?: SecureCBridge;
  }
}

export {};
