import { defineConfig } from '@playwright/test';

// End-to-end tests drive the real Electron application against a real backend
// and a real compile worker started by the global setup. The application runs
// with SECUREC_E2E=1: its window stays hidden and examination mode is tracked
// without taking over the screen, so the tests can run on a machine in use.
export default defineConfig({
  testDir: 'tests/e2e',
  testMatch: /.*\.spec\.ts/,
  timeout: 240_000,
  expect: { timeout: 20_000 },
  workers: 1,
  fullyParallel: false,
  retries: 0,
  reporter: [['list']],
  globalSetup: './tests/e2e/global-setup.ts',
  globalTeardown: './tests/e2e/global-teardown.ts',
});
