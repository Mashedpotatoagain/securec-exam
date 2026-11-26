import { spawnSync } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { _electron as electron, type ElectronApplication, expect, type Page } from '@playwright/test';

import { ACCESS_CODE, API, APP_DIR, SERVER, STAFF_PASSWORD } from './env';

export interface Staff {
  token: string;
  examId: string;
}

async function call<T>(method: string, pathName: string, token: string | null, body?: unknown): Promise<T> {
  const response = await fetch(`${API}${pathName}`, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = (await response.json()) as { data?: T; error?: { code: string; message: string } };
  if (!response.ok) throw new Error(`${method} ${pathName} -> ${response.status} ${payload.error?.code} ${payload.error?.message}`);
  return payload.data as T;
}

export const staffGet = <T>(staff: Staff, pathName: string) => call<T>('GET', pathName, staff.token);
export const staffPost = <T>(staff: Staff, pathName: string, body: unknown = {}) => call<T>('POST', pathName, staff.token, body);
export const staffPut = <T>(staff: Staff, pathName: string, body: unknown = {}) => call<T>('PUT', pathName, staff.token, body);

/** Sign in as the demonstration instructor and prepare the practice examination for an automated run. */
export async function instructor(): Promise<Staff> {
  const tokens = await call<{ access_token: string }>('POST', '/auth/login', null, { email: 'instructor@college.edu', password: STAFF_PASSWORD });
  const exams = await call<{ id: string; name: string }[]>('GET', '/exams', tokens.access_token);
  const exam = exams.find((e) => e.name === 'Practice Examination');
  if (!exam) throw new Error('the practice examination is missing');
  const staff = { token: tokens.access_token, examId: exam.id };
  // The checks below depend on what happens to be running on, or attached to, the machine
  // the tests run on (a second monitor, a conferencing application). They are made advisory
  // for this automated run only, through the same policy screen an instructor would use.
  const policy = await staffGet<{ policy: { mandatory_checks: string[] } }>(staff, `/exams/${exam.id}/policy`);
  const environmentDependent = new Set(['remote_access', 'prohibited_apps', 'display_configuration', 'virtual_machine']);
  await staffPut(staff, `/exams/${exam.id}/policy`, {
    mandatory_checks: policy.policy.mandatory_checks.filter((key) => !environmentDependent.has(key)),
  });
  return staff;
}

export interface Launched {
  app: ElectronApplication;
  page: Page;
  userData: string;
}

/** Start the desktop application with a hidden window and a throw-away profile. */
export async function launch(userData?: string): Promise<Launched> {
  const profile = userData ?? mkdtempSync(path.join(os.tmpdir(), 'securec-e2e-profile-'));
  const app = await electron.launch({
    args: ['.'],
    cwd: APP_DIR,
    env: {
      ...(process.env as Record<string, string>),
      SECUREC_E2E: '1',
      SECUREC_SERVER_URL: SERVER,
      SECUREC_USER_DATA_DIR: profile,
    },
  });
  const page = await app.firstWindow();
  await page.waitForLoadState('domcontentloaded');
  return { app, page, userData: profile };
}

/**
 * Close the application. During an examination the application refuses an
 * ordinary close (it offers the emergency exit instead), so a test that ends
 * mid-examination has to end the process.
 */
export async function closeApp(app: ElectronApplication): Promise<void> {
  const child = app.process();
  await Promise.race([app.close().catch(() => undefined), new Promise((resolve) => setTimeout(resolve, 4000))]);
  if (child.exitCode === null) killTree(child.pid);
}

/** End a process and its children (Electron runs several processes). */
export function killTree(pid: number | undefined): void {
  if (!pid) return;
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/F', '/T', '/PID', String(pid)], { windowsHide: true });
  } else {
    try {
      process.kill(pid, 'SIGKILL');
    } catch {
      /* already gone */
    }
  }
}

export async function signIn(page: Page, roll: string): Promise<void> {
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await page.getByLabel('Roll number or institutional email').fill(roll);
  await page.getByLabel('Examination credential').fill(`DEMO-${roll}`);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Join an examination' })).toBeVisible();
}

export async function join(page: Page): Promise<void> {
  await page.getByLabel('Examination access code').fill(ACCESS_CODE);
  await page.getByRole('button', { name: 'Join' }).click();
}

/** From the access-code screen through preflight and the notice into the waiting room. */
export async function enterWaitingRoom(page: Page): Promise<void> {
  await join(page);
  await expect(page.getByRole('heading', { name: 'System checks' })).toBeVisible();
  await expect(page.getByTestId('preflight-summary')).toContainText('All mandatory checks passed', { timeout: 90_000 });
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page.getByRole('heading', { name: 'Examination and monitoring notice' })).toBeVisible();
  await page.getByTestId('agree').check();
  await page.getByRole('button', { name: 'Enter waiting room' }).click();
}

export async function sessionRow(staff: Staff, roll: string): Promise<Record<string, unknown>> {
  const rows = await staffGet<Record<string, unknown>[]>(staff, `/exams/${staff.examId}/monitor?q=${roll}`);
  const row = rows.find((r) => r.roll_number === roll);
  if (!row) throw new Error(`no session for ${roll}`);
  return row;
}

/** Replace the editor's content by typing, as a student would. */
export async function typeProgram(page: Page, lines: string[]): Promise<void> {
  const input = page.locator('[data-testid="code-editor"] textarea').first();
  await input.focus();
  await page.keyboard.press('Control+A');
  await page.keyboard.press('Delete');
  for (const [index, line] of lines.entries()) {
    if (index > 0) await page.keyboard.press('Enter');
    await page.keyboard.type(line, { delay: 0 });
  }
}
