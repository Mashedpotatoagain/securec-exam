/**
 * Preload script: the only bridge between the sandboxed renderer and the main
 * process.
 *
 * It exposes a fixed set of functions, each bound to one channel. The renderer
 * never receives `ipcRenderer`, cannot name a channel of its own, and gets no
 * access to Node, the file system or the shell. Arguments are validated again
 * in the main process, which is the side that must not trust this one.
 */

import { contextBridge, ipcRenderer } from 'electron';

import { CHANNELS, type SecureCBridge, type SecuritySignal } from './channels';

const call = <T>(channel: string, payload?: unknown): Promise<T> => ipcRenderer.invoke(channel, payload) as Promise<T>;

const bridge: SecureCBridge = {
  getAppInfo: () => call(CHANNELS.appInfo),
  setServerUrl: (payload) => call(CHANNELS.setServerUrl, payload),
  runPreflight: (payload) => call(CHANNELS.runPreflight, payload),
  enterExamMode: (payload) => call(CHANNELS.enterExamMode, payload),
  leaveExamMode: () => call(CHANNELS.leaveExamMode),
  recoverySave: (payload) => call(CHANNELS.recoverySave, payload),
  recoveryLoad: (payload) => call(CHANNELS.recoveryLoad, payload),
  recoveryMarkAcknowledged: (payload) => call(CHANNELS.recoveryMarkAcknowledged, payload),
  recoveryClear: (payload) => call(CHANNELS.recoveryClear, payload),
  eventQueueSave: (payload) => call(CHANNELS.eventQueueSave, payload),
  eventQueueLoad: (payload) => call(CHANNELS.eventQueueLoad, payload),
  startOidc: () => call(CHANNELS.startOidc, {}),
  setFontZoom: (payload) => call(CHANNELS.setFontZoom, payload),
  quit: () => call(CHANNELS.quit),
  onSecuritySignal: (listener) => {
    const handler = (_event: unknown, signal: SecuritySignal) => listener(signal);
    ipcRenderer.on(CHANNELS.signal, handler);
    return () => {
      ipcRenderer.removeListener(CHANNELS.signal, handler);
    };
  },
};

contextBridge.exposeInMainWorld('securec', bridge);
