/**
 * SecureC Exam student client: main process.
 *
 * Security posture (Electron security checklist):
 *  - renderer sandboxed, context-isolated, no Node integration, no webview tag;
 *  - one window, loaded from the bundled `app://` origin with a strict CSP;
 *  - navigation, new windows, downloads and all permissions refused;
 *  - requests limited to the application itself and the examination server;
 *  - a small validated IPC surface (see ipc.ts and channels.ts);
 *  - developer tools unavailable in packaged builds.
 */

import os from 'node:os';
import path from 'node:path';

import { app, BrowserWindow, Menu, nativeTheme, net, safeStorage, screen, session, shell } from 'electron';

import { checkServerUrl, isSameOrigin } from '@securec/shared-validation';

import { createAdapter, currentPlatform } from '../platform';
import { windowsBuild } from '../platform/detect';
import type { ProbeResult } from '../platform/types';
import { type Cipher, RecoveryStore } from '../recovery/store';
import { type AppInfo, CHANNELS, type SecuritySignal, type ServerCheckResult } from './channels';
import { ClientConfig } from './config';
import { ExamMode } from './examMode';
import { handle, type SenderPolicy } from './ipc';
import {
  APP_ORIGIN,
  applySessionLockdown,
  hardenWebContents,
  type LockdownContext,
  registerAppProtocol,
  registerAppScheme,
} from './lockdown';
import { runDesktopOidc } from './oidc';
import { runClientPreflight } from './preflight';

const isPackaged = app.isPackaged;
/** Automated tests drive a hidden window and must not take over the developer's screen. */
const isE2E = !isPackaged && process.env.SECUREC_E2E === '1';
const devServerOrigin = !isPackaged && process.env.SECUREC_DEV_SERVER_URL ? new URL(process.env.SECUREC_DEV_SERVER_URL).origin : '';

if (!isPackaged && process.env.SECUREC_USER_DATA_DIR) {
  // Tests use a throw-away profile so they never touch a real one.
  app.setPath('userData', process.env.SECUREC_USER_DATA_DIR);
}

// A packaged build must not be started with a debugger attached to it.
if (isPackaged && (app.commandLine.hasSwitch('remote-debugging-port') || app.commandLine.hasSwitch('inspect') || app.commandLine.hasSwitch('inspect-brk'))) {
  app.exit(1);
}

registerAppScheme();
app.enableSandbox();

let mainWindow: BrowserWindow | null = null;
let recoveredFromCrash = false;
let quitting = false;

const config = new ClientConfig(app.getPath('userData'), process.resourcesPath, isPackaged);

const cipher: Cipher = {
  available: () => {
    try {
      if (!safeStorage.isEncryptionAvailable()) return false;
      // On Linux without a keyring Electron falls back to a fixed key, which is not protection.
      const backend = process.platform === 'linux' ? safeStorage.getSelectedStorageBackend() : 'os';
      return backend !== 'basic_text';
    } catch {
      return false;
    }
  },
  encrypt: (text) => safeStorage.encryptString(text),
  decrypt: (data) => safeStorage.decryptString(data),
};
const store = new RecoveryStore(path.join(app.getPath('userData'), 'recovery'), cipher);
/** How long an untouched local copy of answers may stay on this computer. */
const RECOVERY_RETENTION_MS = 30 * 24 * 3600 * 1000;

const ownPids = () => app.getAppMetrics().map((metric) => metric.pid);
const adapter = createAdapter({ ownPids, bundleId: 'edu.securec.exam.student', appName: app.getName() });

// Automated tests imitate a network outage through this switch. It exists only in an
// unpackaged build started with SECUREC_E2E=1.
let simulatedOutage = false;
if (isE2E) {
  (globalThis as unknown as { securecE2E: { setOutage(value: boolean): void } }).securecE2E = {
    setOutage: (value) => {
      simulatedOutage = value;
    },
  };
}

const lockdown: LockdownContext = {
  rendererDir: path.join(__dirname, '..', 'dist'),
  devServerOrigin,
  serverOrigin: () => config.serverOrigin,
  isPackaged,
  simulateOutage: isE2E ? () => simulatedOutage : undefined,
};

const sendSignal = (signal: SecuritySignal) => {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send(CHANNELS.signal, signal);
};
const examMode = new ExamMode(() => mainWindow, adapter, sendSignal, isE2E);

const isAppUrl = (url: string) => url.startsWith(`${APP_ORIGIN}/`) || (Boolean(devServerOrigin) && isSameOrigin(url, devServerOrigin));
const senderPolicy: SenderPolicy = {
  allowedWebContentsId: () => (mainWindow && !mainWindow.isDestroyed() ? mainWindow.webContents.id : null),
  isAppUrl,
};

function entryUrl(): string {
  return devServerOrigin ? `${devServerOrigin}/index.html` : `${APP_ORIGIN}/index.html`;
}

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 1024,
    minHeight: 680,
    show: false,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#12151c' : '#f6f7f9',
    title: 'SecureC Exam',
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      nodeIntegrationInWorker: false,
      nodeIntegrationInSubFrames: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      webviewTag: false,
      devTools: !isPackaged,
      spellcheck: false,
      navigateOnDragDrop: false,
      enableWebSQL: false,
      backgroundThrottling: false,
    },
  });
  const win = mainWindow;

  win.once('ready-to-show', () => {
    if (!isE2E) win.show();
  });

  // Closing during an examination goes through the visible emergency exit, which saves work first.
  win.on('close', (event) => {
    if (examMode.isActive && !quitting) {
      event.preventDefault();
      sendSignal({ type: 'close-requested' });
    }
  });
  win.on('closed', () => {
    examMode.leave('window closed');
    mainWindow = null;
  });

  // If the page's process dies or hangs, release the screen at once, then offer the student their work back.
  win.webContents.on('render-process-gone', () => {
    examMode.leave('renderer process ended');
    recoveredFromCrash = true;
    if (!win.isDestroyed()) void win.loadURL(entryUrl());
  });
  win.on('unresponsive', () => {
    examMode.leave('window stopped responding');
  });

  void win.loadURL(entryUrl());
}

async function checkServer(url: string): Promise<ServerCheckResult> {
  const fail = (reason: string): ServerCheckResult => ({ ok: false, origin: '', institution: '', minClientVersion: '', reason });
  if (config.serverLocked) return fail('The server address is set by your institution and cannot be changed.');
  const check = checkServerUrl(url, config.allowInsecureHttp);
  if (!check.ok) return fail(check.reason);
  try {
    const response = await net.fetch(`${check.origin}/api/v1/health`, { redirect: 'error', signal: AbortSignal.timeout(8000) });
    if (!response.ok) return fail(`The server answered with status ${response.status}.`);
    const body = (await response.json()) as { data?: { service?: string; institution?: string; min_client_version?: string } };
    if (body.data?.service !== 'securec-exam') return fail('That address is not a SecureC Exam server.');
    config.setServerOrigin(check.origin);
    return {
      ok: true,
      origin: check.origin,
      institution: body.data.institution ?? '',
      minClientVersion: body.data.min_client_version ?? '',
      reason: '',
    };
  } catch {
    return fail('The server could not be reached. Check the address and your network connection.');
  }
}

function accessibilityProbe(): ProbeResult {
  const notes = ['Font scaling, light, dark and high-contrast themes and full keyboard operation are available.'];
  if (app.accessibilitySupportEnabled) notes.push('Assistive technology is active and supported.');
  if (nativeTheme.shouldUseHighContrastColors) notes.push('The system high-contrast setting is honoured.');
  return { status: 'SUPPORTED_ACTIVE', detail: notes.join(' ') };
}

function registerIpc(): void {
  const build = process.platform === 'win32' ? windowsBuild(os.release()) : null;

  handle(CHANNELS.appInfo, null, senderPolicy, async (): Promise<AppInfo> => {
    const info: AppInfo = {
      version: app.getVersion(),
      platform: currentPlatform() ?? 'unsupported',
      osVersion: adapter ? await adapter.describe() : `${os.type()} ${os.release()}`,
      isPackaged,
      instanceId: config.instanceId,
      launchId: config.launchId,
      serverOrigin: config.serverOrigin,
      serverLocked: config.serverLocked,
      recoveredFromCrash,
    };
    recoveredFromCrash = false;
    return info;
  });

  handle(CHANNELS.setServerUrl, 'setServerUrl', senderPolicy, async ({ url }) => {
    const result = await checkServer(url);
    // The Content Security Policy names the server, so the page is reloaded to pick it up.
    if (result.ok && mainWindow && !mainWindow.isDestroyed()) {
      setTimeout(() => mainWindow?.webContents.reload(), 50);
    }
    return result;
  });

  handle(CHANNELS.runPreflight, 'runPreflight', senderPolicy, (options) =>
    runClientPreflight(
      {
        adapter,
        store,
        displayCount: () => screen.getAllDisplays().length,
        canEnterKiosk: () => screen.getAllDisplays().length > 0,
        contentProtection: () => ExamMode.contentProtectionSupport(process.platform, build),
        accessibility: accessibilityProbe,
      },
      options,
    ),
  );

  handle(CHANNELS.enterExamMode, 'enterExamMode', senderPolicy, ({ sessionId: _sessionId, ...options }) =>
    examMode.enter(options, build),
  );
  handle(CHANNELS.leaveExamMode, null, senderPolicy, () => examMode.leave('requested by the application'));

  handle(CHANNELS.recoverySave, 'recoverySave', senderPolicy, (record) => store.save(record));
  handle(CHANNELS.recoveryLoad, 'recoveryLoad', senderPolicy, ({ sessionId }) => store.load(sessionId));
  handle(CHANNELS.recoveryMarkAcknowledged, 'recoveryMarkAcknowledged', senderPolicy, ({ sessionId, questionId, revisionNo }) =>
    store.markAcknowledged(sessionId, questionId, revisionNo),
  );
  handle(CHANNELS.recoveryClear, 'recoveryClear', senderPolicy, ({ sessionId }) => store.clear(sessionId));
  handle(CHANNELS.eventQueueSave, 'eventQueueSave', senderPolicy, ({ sessionId, events }) => store.saveEvents(sessionId, events));
  handle(CHANNELS.eventQueueLoad, 'eventQueueLoad', senderPolicy, ({ sessionId }) => store.loadEvents(sessionId));

  handle(CHANNELS.startOidc, 'startOidc', senderPolicy, () => {
    if (examMode.isActive) throw new Error('Sign-in is not available during an examination.');
    const origin = config.serverOrigin;
    if (!origin) throw new Error('No examination server is configured.');
    // The only URL this application ever hands to the system browser.
    return runDesktopOidc(origin, async (url) => {
      if (!isSameOrigin(url, origin)) throw new Error('refused to open an unexpected address');
      await shell.openExternal(url);
    });
  });

  handle(CHANNELS.setFontZoom, 'setFontZoom', senderPolicy, ({ factor }) => {
    mainWindow?.webContents.setZoomFactor(factor);
  });

  handle(CHANNELS.quit, null, senderPolicy, () => {
    // A controlled exit: the renderer calls this only after saving and leaving examination mode.
    examMode.leave('application exit');
    quitting = true;
    app.quit();
  });
}

function buildMenu(): void {
  if (process.platform !== 'darwin') {
    Menu.setApplicationMenu(null);
    return;
  }
  // macOS delivers copy, cut and paste through menu roles; without them the
  // editor's guarded clipboard handling would never see the events.
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      { label: app.getName(), submenu: [{ role: 'about' }, { type: 'separator' }, { role: 'hide' }, { role: 'quit' }] },
      {
        label: 'Edit',
        submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }],
      },
    ]),
  );
}

if (!app.requestSingleInstanceLock()) {
  // Only one examination window may exist on a machine.
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.on('web-contents-created', (_event, contents) => hardenWebContents(contents, lockdown));

  app.on('before-quit', (event) => {
    if (examMode.isActive && !quitting) {
      event.preventDefault();
      sendSignal({ type: 'close-requested' });
      return;
    }
    examMode.leave('application exit');
  });

  app.on('window-all-closed', () => app.quit());

  void app.whenReady().then(() => {
    registerAppProtocol(lockdown);
    applySessionLockdown(session.defaultSession, lockdown);
    buildMenu();
    registerIpc();
    createWindow();
    // A local copy of answers normally goes when the server confirms the submission. Copies of
    // sessions that ended some other way are not kept on the student's computer indefinitely.
    void store.purgeOlderThan(RECOVERY_RETENTION_MS).catch(() => undefined);
  });
}
