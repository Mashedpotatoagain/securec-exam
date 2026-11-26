import { defineConfig } from '@playwright/test';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * End-to-end test against the real backend with demonstration data.
 *
 *   npm run test:e2e -w @securec/admin-web
 *
 * Playwright starts both servers and stops them afterwards:
 *   1. the backend, on a throwaway SQLite database that is reset to the
 *      demonstration data every time;
 *   2. a production build of the portal, served by `vite preview`, so the test
 *      runs under the same strict Content Security Policy as a deployment.
 *
 * Browser binaries are not downloaded: the test drives the installed Microsoft
 * Edge. Everything runs in one worker to keep memory use low.
 *
 * The database file (services/backend/.data/e2e-admin.sqlite3) is left behind
 * for inspection after a failure; delete it when you are done.
 */

const here = fileURLToPath(new URL('.', import.meta.url));
const repoRoot = resolve(here, '../..');
const backendDir = resolve(repoRoot, 'services/backend');
const python = resolve(repoRoot, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');

const API_ORIGIN = 'http://127.0.0.1:8000';
const PORTAL_ORIGIN = 'http://127.0.0.1:5173';
const E2E_OUT_DIR = 'dist-e2e';

export default defineConfig({
  testDir: 'tests',
  outputDir: 'test-results',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: PORTAL_ORIGIN,
    channel: 'msedge',
    headless: true,
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    launchOptions: { args: ['--disable-gpu', '--disable-extensions'] },
  },
  webServer: [
    {
      name: 'backend',
      command: `"${python}" -m app.cli reset-demo --yes && "${python}" -m uvicorn app.main:app --host 127.0.0.1 --port 8000`,
      cwd: backendDir,
      url: `${API_ORIGIN}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 180_000,
      stdout: 'ignore',
      stderr: 'pipe',
      env: {
        SECUREC_ENV: 'development',
        SECUREC_DEMO_MODE: '1',
        SECUREC_AUTO_CREATE_SCHEMA: '1',
        SECUREC_DATABASE_URL: 'sqlite:///./.data/e2e-admin.sqlite3',
        SECUREC_ALLOWED_EMAIL_DOMAINS: '',
        SECUREC_LOG_LEVEL: 'WARNING',
        // The suite signs in more often in a minute than a person would.
        SECUREC_LOGIN_RATE_PER_MINUTE: '300',
      },
    },
    {
      name: 'portal',
      command: 'npx vite build && npx vite preview',
      cwd: here,
      url: `${PORTAL_ORIGIN}/signin`,
      reuseExistingServer: false,
      timeout: 180_000,
      stdout: 'ignore',
      stderr: 'pipe',
      env: {
        VITE_API_BASE_URL: API_ORIGIN,
        SECUREC_OUT_DIR: E2E_OUT_DIR,
      },
    },
  ],
});
