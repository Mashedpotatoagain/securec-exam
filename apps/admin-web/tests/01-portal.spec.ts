import { expect, test } from '@playwright/test';
import { EXAM, signInToExaminations as signIn, tabs, watchForProblems } from './support';

/**
 * Runs against the real backend with demonstration data (see playwright.config.ts).
 * The spec files run in name order and share one database: here the instructor
 * starts the examination; 02-full-flow.spec.ts then works in the running examination.
 */

test.describe.configure({ mode: 'serial' });

test('instructor reviews the practice examination, starts it and sees the live monitor', async ({ page }) => {
  const problems = watchForProblems(page);
  await signIn(page, 'instructor@college.edu');

  // The page is served under the strict policy, with the API origin as the only other place to connect to.
  const policy = await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content');
  expect(policy).toContain("script-src 'self';");
  expect(policy).toContain("style-src 'self';");
  expect(policy).toContain("connect-src 'self' http://127.0.0.1:8000 ws://127.0.0.1:8000;");
  expect(policy).not.toContain('unsafe-inline');

  // Light and dark themes follow the system preference.
  const background = () => page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor);
  await page.emulateMedia({ colorScheme: 'light' });
  expect(await background()).toBe('rgb(243, 244, 247)');
  await page.emulateMedia({ colorScheme: 'dark' });
  expect(await background()).toBe('rgb(14, 17, 23)');
  await page.emulateMedia({ colorScheme: 'light' });

  // Keyboard: the first Tab stop is the skip link.
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to main content' })).toBeFocused();

  // ----- open the examination -----
  await page.getByRole('link', { name: EXAM }).click();
  await expect(page.getByRole('heading', { name: EXAM, level: 1 })).toBeVisible();
  await expect(page).toHaveURL(/\/exams\/[0-9a-f-]{36}\/setup$/);
  await expect(page.getByTestId('access-code')).toHaveText('DEMO26');
  await expect(page.getByText(/5 questions · 20 students/)).toBeVisible();
  await expect(page.getByText('Published', { exact: true })).toBeVisible();
  await expect(tabs(page).getByRole('link')).toHaveCount(11);

  // ----- five questions -----
  await tabs(page).getByRole('link', { name: 'Questions' }).click();
  await expect(page.getByRole('heading', { level: 3, name: /^Question \d+\./ })).toHaveCount(5);

  // ----- twenty students on the roster -----
  await tabs(page).getByRole('link', { name: 'Roster' }).click();
  await expect(page.getByText('Showing 1–20 of 20 students')).toBeVisible();
  await expect(page.getByRole('table', { name: 'Students registered for this examination' }).getByRole('row')).toHaveCount(21);

  // ----- start the examination, behind a confirmation dialog -----
  await tabs(page).getByRole('link', { name: 'Setup' }).click();
  const start = page.getByRole('button', { name: 'Start', exact: true });
  await start.click();
  const dialog = page.getByRole('dialog', { name: 'Start the examination now?' });
  await expect(dialog).toBeVisible();
  // Focus moved into the dialog, Escape closes it without acting, and focus returns to the button.
  expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(start).toBeFocused();
  await expect(page.getByText('Published', { exact: true })).toBeVisible();

  await start.click();
  await dialog.getByRole('button', { name: 'Start examination' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText('Running', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Pause', exact: true })).toBeVisible();

  // ----- the monitor shows the counters over the live connection -----
  await tabs(page).getByRole('link', { name: 'Monitor' }).click();
  await expect(page.getByTestId('counter-registered')).toContainText('20');
  await expect(page.getByTestId('counter-not_joined')).toContainText('20');
  await expect(page.getByTestId('counter-writing')).toContainText('0');
  await expect(page.getByTestId('connection-state')).toContainText('Live');
  await expect(page.getByText('Showing 1–20 of 20 students')).toBeVisible();
  await expect(page.getByRole('table', { name: 'Students in this examination, updated live' }).getByText('Not joined').first()).toBeVisible();

  // ----- a reload keeps the session: the refresh token in sessionStorage is exchanged for a new pair -----
  await page.reload();
  await expect(page.getByTestId('connection-state')).toContainText('Live');
  const stored = await page.evaluate(() => ({
    session: Object.keys(window.sessionStorage),
    local: Object.keys(window.localStorage),
  }));
  expect(stored.session).toEqual(['securec.admin.refresh']);
  expect(stored.local).toEqual([]);

  // ----- sign out -----
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in to SecureC Exam' })).toBeVisible();
  expect(await page.evaluate(() => window.sessionStorage.length)).toBe(0);

  expect(problems).toEqual([]);
});

test('teaching assistant sees submissions but neither the monitor nor incidents', async ({ page }) => {
  const problems = watchForProblems(page);
  await signIn(page, 'ta1@college.edu');
  await expect(page.getByRole('link', { name: 'Administration' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Create examination' })).toHaveCount(0);

  await page.getByRole('link', { name: EXAM }).click();
  await expect(page.getByRole('heading', { name: EXAM, level: 1 })).toBeVisible();
  // A teaching assistant lands on the submissions.
  await expect(page).toHaveURL(/\/exams\/[0-9a-f-]{36}\/submissions$/);

  await expect(tabs(page).getByRole('link', { name: 'Submissions' })).toBeVisible();
  await expect(tabs(page).getByRole('link', { name: 'Monitor' })).toHaveCount(0);
  await expect(tabs(page).getByRole('link', { name: 'Incidents' })).toHaveCount(0);
  await expect(tabs(page).getByRole('link', { name: 'Setup' })).toHaveCount(0);
  await expect(tabs(page).getByRole('link')).toHaveText(['Questions', 'Roster', 'Submissions']);
  await expect(page.getByText('No submissions yet')).toBeVisible();

  // Typing the monitor's address does not help: the portal refuses the section (and the server would refuse the data).
  await page.goto(page.url().replace(/\/submissions$/, '/monitor'));
  await expect(page.getByText('You do not have access to this section')).toBeVisible();
  await expect(page.getByTestId('counter-registered')).toHaveCount(0);

  expect(problems).toEqual([]);
});
