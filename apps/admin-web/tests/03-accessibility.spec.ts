import { expect, test, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { openExam, openTab, signIn, signInToExaminations, watchForProblems } from './support';

/**
 * Automated accessibility checks on the real pages, with the data the earlier
 * spec files created. For every page, in the light and the dark scheme:
 *
 *   - every form control has a label and every button and link has a name;
 *   - one h1, no skipped heading levels, one main landmark, a page language;
 *   - every table has a caption and scoped header cells; no duplicate ids;
 *   - rendered text meets WCAG AA contrast against its actual background.
 *
 * Plus keyboard checks: the skip link, reaching every control with Tab in
 * document order, and a visible focus indicator on each of them.
 *
 * These checks do not replace testing with a screen reader or by people who
 * rely on assistive technology.
 *
 * Set SECUREC_SCREENSHOT_DIR to also save a screenshot of every audited page.
 */

test.describe.configure({ mode: 'serial' });

const SCREENSHOT_DIR = process.env.SECUREC_SCREENSHOT_DIR ?? '';
const monitorStudents = (page: Page) => page.getByRole('table', { name: 'Students in this examination, updated live' });

/** Runs in the page. Returns a list of problems; empty means the page passed. */
function auditInPage(): string[] {
  const problems: string[] = [];
  const isVisible = (element: Element): boolean => {
    const rect = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    return rect.width > 1 && rect.height > 1 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const describe = (element: Element): string => {
    const text = (element.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 40);
    return `<${element.tagName.toLowerCase()}${element.id ? ` id="${element.id}"` : ''}> "${text}"`;
  };

  // ----- structure -----
  if (!document.documentElement.lang) problems.push('The page has no language.');
  if (!document.title.trim()) problems.push('The page has no title.');
  if (document.querySelectorAll('main').length !== 1) problems.push(`Expected one main landmark, found ${document.querySelectorAll('main').length}.`);

  const hiddenFromAt = (element: Element) => element.closest('[aria-hidden="true"]') !== null;
  const headings = [...document.querySelectorAll('h1, h2, h3, h4, h5, h6')].filter((heading) => isVisible(heading) || heading.classList.contains('sr-only')).filter((heading) => !hiddenFromAt(heading));
  const levels = headings.map((heading) => Number(heading.tagName[1]));
  const h1Count = levels.filter((level) => level === 1).length;
  // While a modal dialog is open the page behind it, h1 included, is hidden from assistive technology.
  const modalOpen = document.querySelector('[role="dialog"]') !== null;
  if (!modalOpen && h1Count !== 1) problems.push(`Expected exactly one h1, found ${h1Count}.`);
  for (let index = 1; index < levels.length; index += 1) {
    if (levels[index]! - levels[index - 1]! > 1) problems.push(`Heading level jumps from h${levels[index - 1]} to h${levels[index]} at ${describe(headings[index]!)}.`);
  }

  const ids = new Map<string, number>();
  for (const element of document.querySelectorAll('[id]')) ids.set(element.id, (ids.get(element.id) ?? 0) + 1);
  for (const [id, count] of ids) if (count > 1) problems.push(`The id "${id}" is used ${count} times.`);

  // ----- names -----
  for (const control of document.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>('input:not([type=hidden]), select, textarea')) {
    if (hiddenFromAt(control)) continue;
    const labelled = (control.labels?.length ?? 0) > 0 || control.getAttribute('aria-label') || control.getAttribute('aria-labelledby');
    if (!labelled) problems.push(`Form control without a label: ${describe(control)}.`);
    const describedBy = control.getAttribute('aria-describedby');
    for (const id of describedBy ? describedBy.split(/\s+/) : []) {
      if (!document.getElementById(id)) problems.push(`aria-describedby points at a missing element "${id}" on ${describe(control)}.`);
    }
  }
  const isRendered = (element: Element): boolean => {
    const style = getComputedStyle(element);
    return style.visibility !== 'hidden' && style.display !== 'none' && element.closest('[hidden]') === null;
  };
  for (const control of document.querySelectorAll('button, a[href], [role="button"], summary')) {
    // Size does not matter here: a focusable control with no name is a problem even when it has no area.
    if (hiddenFromAt(control) || !isRendered(control)) continue;
    const name = (control.getAttribute('aria-label') ?? control.textContent ?? '').trim();
    if (!name) problems.push(`Button or link without a name: ${describe(control)}.`);
  }
  for (const image of document.querySelectorAll('img')) if (!image.hasAttribute('alt')) problems.push(`Image without alt text: ${describe(image)}.`);
  for (const dialog of document.querySelectorAll('[role="dialog"]')) {
    if (!dialog.getAttribute('aria-labelledby') && !dialog.getAttribute('aria-label')) problems.push('Dialog without a name.');
  }

  // ----- tables -----
  for (const table of document.querySelectorAll('table')) {
    if (!table.caption?.textContent?.trim()) problems.push('Table without a caption.');
    for (const cell of table.querySelectorAll('th')) if (!cell.getAttribute('scope')) problems.push(`Header cell without scope: ${describe(cell)}.`);
  }

  // ----- contrast of rendered text -----
  const canvas = document.createElement('canvas');
  canvas.width = 1;
  canvas.height = 1;
  const context = canvas.getContext('2d', { willReadFrequently: true });
  if (!context) return [...problems, 'Could not create a canvas to measure colours.'];
  type Rgba = [number, number, number, number];
  const cache = new Map<string, Rgba>();
  const parse = (css: string): Rgba => {
    const known = cache.get(css);
    if (known) return known;
    context.clearRect(0, 0, 1, 1);
    context.fillStyle = css;
    context.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = context.getImageData(0, 0, 1, 1).data;
    const value: Rgba = [r ?? 0, g ?? 0, b ?? 0, (a ?? 0) / 255];
    cache.set(css, value);
    return value;
  };
  const over = (top: Rgba, bottom: Rgba): Rgba => {
    const alpha = top[3];
    return [top[0] * alpha + bottom[0] * (1 - alpha), top[1] * alpha + bottom[1] * (1 - alpha), top[2] * alpha + bottom[2] * (1 - alpha), 1];
  };
  const luminance = (colour: Rgba): number => {
    const channel = (value: number) => {
      const v = value / 255;
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * channel(colour[0]) + 0.7152 * channel(colour[1]) + 0.0722 * channel(colour[2]);
  };
  const backgroundOf = (element: Element): Rgba => {
    const chain: Element[] = [];
    for (let current: Element | null = element; current; current = current.parentElement) chain.unshift(current);
    let colour: Rgba = [255, 255, 255, 1];
    for (const ancestor of chain) {
      const layer = parse(getComputedStyle(ancestor).backgroundColor);
      if (layer[3] > 0) colour = over(layer, colour);
    }
    return colour;
  };
  const failures = new Map<string, string>();
  const check = (element: Element, sample: string) => {
    if (!isVisible(element) || element.closest(':disabled, [aria-disabled="true"], option')) return;
    // Text inside something faded as a whole cannot be measured from colours alone.
    for (let current: Element | null = element; current; current = current.parentElement) {
      if (Number(getComputedStyle(current).opacity) < 1) return;
    }
    const style = getComputedStyle(element);
    const background = backgroundOf(element);
    const foreground = over(parse(style.color), background);
    const [high, low] = [luminance(foreground), luminance(background)].sort((a, b) => b - a) as [number, number];
    const ratio = (high + 0.05) / (low + 0.05);
    const size = Number.parseFloat(style.fontSize);
    const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
    const required = large ? 3 : 4.5;
    if (ratio + 0.005 < required) {
      const key = `${style.color} on rgb(${background.slice(0, 3).map(Math.round).join(', ')})`;
      if (!failures.has(key)) failures.set(key, `Contrast ${ratio.toFixed(2)}:1 is below ${required}:1 for "${sample.trim().slice(0, 40)}" (${key}).`);
    }
  };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent ?? '';
    if (text.trim() && node.parentElement) check(node.parentElement, text);
  }
  for (const control of document.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]), select, textarea')) {
    check(control, control.value || control.getAttribute('placeholder') || control.tagName);
  }
  problems.push(...failures.values());
  return problems;
}

async function audit(page: Page, name: string): Promise<void> {
  for (const scheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    const problems = await page.evaluate(auditInPage);
    expect(problems, `${name}, ${scheme} scheme`).toEqual([]);
    if (SCREENSHOT_DIR) {
      await mkdir(SCREENSHOT_DIR, { recursive: true });
      await page.screenshot({ path: join(SCREENSHOT_DIR, `${name.replace(/[^a-z0-9]+/gi, '-').toLowerCase()}-${scheme}.png`), fullPage: true });
    }
  }
  await page.emulateMedia({ colorScheme: 'light' });
}

/** Tab through the whole page and report controls that were skipped, visited out of order, or had no visible focus. */
async function keyboardWalk(page: Page): Promise<string[]> {
  const expected = await page.evaluate(() => {
    const selector = 'a[href], button:not(:disabled), input:not(:disabled):not([type=hidden]), select:not(:disabled), textarea:not(:disabled), summary, [tabindex="0"]';
    const elements = [...document.querySelectorAll<HTMLElement>(selector)].filter((element) => {
      const style = getComputedStyle(element);
      return style.visibility !== 'hidden' && style.display !== 'none' && element.closest('[aria-hidden="true"], [inert]') === null && element.offsetParent !== null;
    });
    elements.forEach((element, index) => element.setAttribute('data-walk', String(index)));
    const positive = [...document.querySelectorAll('[tabindex]')].filter((element) => Number(element.getAttribute('tabindex')) > 0).length;
    return { count: elements.length, positive };
  });
  const problems: string[] = [];
  if (expected.positive > 0) problems.push(`${expected.positive} elements use a positive tabindex, which changes the tab order.`);

  // Start from the top of the document: focus a temporary first element, then remove it.
  await page.evaluate(() => {
    const start = document.createElement('span');
    start.tabIndex = -1;
    document.body.prepend(start);
    start.focus();
    start.remove();
    window.scrollTo(0, 0);
  });
  const visited: number[] = [];
  for (let step = 0; step < expected.count; step += 1) {
    await page.keyboard.press('Tab');
    const state = await page.evaluate(() => {
      const element = document.activeElement as HTMLElement | null;
      if (!element || element === document.body) return null;
      const style = getComputedStyle(element);
      return {
        index: element.getAttribute('data-walk'),
        outline: style.outlineStyle !== 'none' && Number.parseFloat(style.outlineWidth) >= 2,
        label: `<${element.tagName.toLowerCase()}> "${(element.getAttribute('aria-label') ?? element.textContent ?? '').trim().slice(0, 40)}"`,
      };
    });
    if (!state) {
      problems.push(`Tab press ${step + 1} left the page with nothing focused.`);
      break;
    }
    if (state.index === null) problems.push(`Focus reached an unexpected element: ${state.label}.`);
    else visited.push(Number(state.index));
    if (!state.outline) problems.push(`No visible focus indicator on ${state.label}.`);
  }
  const inOrder = visited.every((value, index) => index === 0 || value > visited[index - 1]!);
  if (!inOrder) problems.push(`Focus did not follow the document order: ${visited.join(', ')}.`);
  if (visited.length !== expected.count) problems.push(`Reached ${visited.length} of ${expected.count} controls with Tab.`);
  await page.evaluate(() => document.querySelectorAll('[data-walk]').forEach((element) => element.removeAttribute('data-walk')));
  return problems;
}

test('sign-in page', async ({ page }) => {
  await page.goto('/signin');
  await expect(page.getByRole('heading', { name: 'Sign in to SecureC Exam' })).toBeVisible();
  await audit(page, 'sign-in');

  // The audit must be able to fail. Plant known problems, expect each to be reported, then remove them.
  await page.evaluate(() => {
    const planted = document.createElement('div');
    planted.id = 'planted-problems';
    const faint = document.createElement('p');
    faint.textContent = 'Faint text';
    faint.style.color = '#b8b8b8';
    faint.style.backgroundColor = '#ffffff';
    const heading = document.createElement('h4');
    heading.textContent = 'Skipped level';
    const table = document.createElement('table');
    table.createTHead().insertRow().appendChild(document.createElement('th')).textContent = 'Column';
    planted.append(faint, document.createElement('input'), document.createElement('button'), heading, table);
    document.querySelector('main')?.append(planted);
  });
  const planted = (await page.evaluate(auditInPage)).join(' | ');
  expect(planted).toMatch(/Contrast 1\.\d+:1 is below 4\.5:1 for "Faint text"/);
  expect(planted).toContain('Form control without a label');
  expect(planted).toContain('Button or link without a name');
  expect(planted).toContain('Heading level jumps from h1 to h4');
  expect(planted).toContain('Table without a caption');
  expect(planted).toContain('Header cell without scope');
  await page.evaluate(() => document.getElementById('planted-problems')?.remove());
  // A failed sign-in is announced and leaves the form usable.
  await signIn(page, 'instructor@college.edu', 'wrong-password');
  await expect(page.getByRole('alert')).toContainText('Incorrect email or password');
  await audit(page, 'sign-in-error');
  expect(await keyboardWalk(page)).toEqual([]);
});

test('examination pages, in both colour schemes', async ({ page }) => {
  test.setTimeout(180_000);
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');
  await audit(page, 'examinations');

  // The skip link is the first stop and moves focus to the main region.
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to main content' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('main#main')).toBeFocused();

  await page.getByRole('button', { name: 'Create examination' }).click();
  await expect(page.getByRole('dialog', { name: 'Create examination' })).toBeVisible();
  await audit(page, 'create-examination-dialog');
  await page.keyboard.press('Escape');

  await openExam(page);
  await expect(page.getByTestId('access-code')).toBeVisible();
  await audit(page, 'setup');
  expect(await keyboardWalk(page)).toEqual([]);

  await page.getByRole('button', { name: 'Pause', exact: true }).click();
  await expect(page.getByRole('dialog', { name: 'Pause the examination?' })).toBeVisible();
  await audit(page, 'confirm-dialog');
  await page.keyboard.press('Escape');

  await openTab(page, 'Questions');
  await expect(page.getByRole('heading', { level: 3, name: /^Question 1\./ })).toBeVisible();
  await audit(page, 'questions');

  await openTab(page, 'Roster');
  await expect(page.getByText('Showing 1–20 of 20 students')).toBeVisible();
  await audit(page, 'roster');

  await openTab(page, 'Staff');
  await expect(page.getByRole('table', { name: 'Staff assigned to this examination' })).toBeVisible();
  await audit(page, 'staff');

  await openTab(page, 'Policy');
  await expect(page.getByLabel('Preset')).toBeVisible();
  await audit(page, 'policy');

  await openTab(page, 'Monitor');
  await expect(page.getByTestId('connection-state')).toContainText('Live');
  await expect(page.getByText('Showing 1–20 of 20 students')).toBeVisible();
  await audit(page, 'monitor');
  expect(await keyboardWalk(page)).toEqual([]);

  await monitorStudents(page).getByRole('link', { name: 'CS001' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'CS001 · Demo Student 01' })).toBeVisible();
  await page.getByRole('button', { name: 'View code', exact: true }).click();
  await expect(page.getByRole('region', { name: /^Source code: CS001/ }).first()).toBeVisible();
  await audit(page, 'student-detail');

  await openTab(page, 'Incidents');
  await page.getByRole('table', { name: 'Incidents of this examination' }).getByRole('link', { name: 'Exam focus lost' }).first().click();
  await expect(page.getByRole('heading', { name: 'Incident detail' })).toBeVisible();
  await expect(page.getByRole('heading', { name: /^Review history/ })).toBeVisible();
  await audit(page, 'incidents');

  await openTab(page, 'Submissions');
  await expect(page.getByRole('table', { name: 'Submitted files' })).toBeVisible();
  await audit(page, 'submissions');
  await page.getByRole('button', { name: 'View code of CS001, Q1' }).click();
  await expect(page.getByRole('dialog').getByRole('region', { name: /^Source code/ })).toBeVisible();
  await audit(page, 'submission-file-dialog');
  await page.keyboard.press('Escape');

  await openTab(page, 'Similarity');
  await page.getByRole('button', { name: /^Open the report/ }).first().click();
  await page.getByRole('button', { name: /^Compare CS00[12] with CS00[12] side by side$/ }).click();
  await expect(page.getByText(/^Matching lines: \d/)).toHaveCount(2);
  await audit(page, 'similarity');

  await openTab(page, 'Extensions and exceptions');
  await expect(page.getByRole('table', { name: 'Additional-time allowances' })).toBeVisible();
  await expect(page.getByRole('table', { name: 'Preflight waivers' })).toBeVisible();
  await audit(page, 'extensions');

  await openTab(page, 'Audit');
  await expect(page.getByRole('table', { name: 'Audit trail of this examination' })).toBeVisible();
  await audit(page, 'audit');

  // ----- a narrow screen: nothing is cut off; wide tables scroll inside their own region -----
  await page.setViewportSize({ width: 390, height: 800 });
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  for (const name of ['Setup', 'Questions', 'Roster', 'Staff', 'Policy', 'Incidents', 'Submissions', 'Similarity', 'Extensions and exceptions', 'Audit']) {
    await openTab(page, name);
    await expect(page.locator('main section').first()).toBeVisible();
    expect(await overflow(), `horizontal overflow of the ${name} tab at 390 px`).toBeLessThanOrEqual(1);
  }
  await openTab(page, 'Monitor');
  await expect(page.getByTestId('connection-state')).toContainText('Live');
  await expect(page.getByText('Showing 1–20 of 20 students')).toBeVisible();
  expect(await overflow(), 'horizontal overflow of the Monitor tab at 390 px').toBeLessThanOrEqual(1);
  await audit(page, 'monitor-narrow');
  await monitorStudents(page).getByRole('link', { name: 'CS001' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'CS001 · Demo Student 01' })).toBeVisible();
  expect(await overflow(), 'horizontal overflow of the student record at 390 px').toBeLessThanOrEqual(1);

  expect(problems).toEqual([]);
});

test('administration pages, in both colour schemes', async ({ page }) => {
  await signInToExaminations(page, 'admin@college.edu');
  await page.getByRole('link', { name: 'Administration' }).click();
  await expect(page.getByRole('table', { name: 'User accounts' })).toBeVisible();
  await audit(page, 'admin-users');
  expect(await keyboardWalk(page)).toEqual([]);

  await page.getByRole('link', { name: 'Courses' }).click();
  await expect(page.getByRole('table', { name: 'Courses' })).toBeVisible();
  await audit(page, 'admin-courses');

  await page.getByRole('link', { name: 'Institution settings' }).click();
  await expect(page.getByLabel(/^Support contact/)).toBeVisible();
  await audit(page, 'admin-settings');

  await page.getByRole('link', { name: 'System status' }).click();
  await expect(page.getByRole('heading', { name: 'Execution queue' })).toBeVisible();
  await audit(page, 'admin-system');

  await page.getByRole('link', { name: 'Audit log' }).click();
  await expect(page.getByRole('table', { name: 'System audit log' })).toBeVisible();
  await audit(page, 'admin-audit');

  await page.getByRole('link', { name: 'Change password' }).click();
  await expect(page.getByRole('heading', { name: 'Change password' })).toBeVisible();
  await audit(page, 'change-password');
});
