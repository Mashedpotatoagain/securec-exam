/**
 * End-to-end: the real desktop application, the real backend, a real compile
 * worker. Staff actions (start, approve) go through the staff API.
 *
 * What these tests do NOT cover, by design, so they can run on a machine in use:
 *  - the real kiosk window and screen-capture exclusion (the application runs
 *    with a hidden window and examination mode in dry-run);
 *  - a paste from the real system clipboard (the tests dispatch a paste event
 *    carrying its own data instead of overwriting the developer's clipboard).
 * Both are listed for manual verification in docs/TESTING_REPORT.md.
 */

import { type ElectronApplication, expect, test } from '@playwright/test';

import { closeApp, enterWaitingRoom, instructor, killTree, launch, sessionRow, signIn, type Staff, staffGet, staffPost, typeProgram } from './helpers';

const GRADE_PROGRAM = [
  '#include <stdio.h>',
  'int main(void){int m;scanf("%d",&m);if(m<0||m>100)puts("INVALID");else if(m>=90)puts("A");else if(m>=75)puts("B");else if(m>=60)puts("C");else if(m>=40)puts("D");else puts("F");return 0;}',
];

interface Detail {
  events: { category: string; details: Record<string, unknown>; enforcement_action: string; confidence: string }[];
  session: { state: string; paste_block_count: number; deadline_at: string };
}

async function detail(staff: Staff, sessionId: string): Promise<Detail> {
  return staffGet<Detail>(staff, `/sessions/${sessionId}/detail`);
}

async function latestSource(staff: Staff, sessionId: string): Promise<string> {
  const code = await staffGet<{ revisions: { source: string; revision_no: number }[] }>(staff, `/sessions/${sessionId}/code`);
  return code.revisions[0]?.source ?? '';
}

let staff: Staff;

/** Imitate a network outage: the application's request filter cancels everything sent to the server. */
async function setOutage(app: ElectronApplication, value: boolean): Promise<void> {
  await app.evaluate((_electron, flag) => {
    (globalThis as unknown as { securecE2E: { setOutage(v: boolean): void } }).securecE2E.setOutage(flag);
  }, value);
}

test.beforeAll(async () => {
  staff = await instructor();
});

test('a student sits the examination from sign-in to a server-confirmed receipt', async () => {
  const { app, page } = await launch();
  try {
    // The page has no Node, no Electron, and only the fixed bridge.
    const surface = await page.evaluate(() => ({
      require: typeof (window as unknown as { require?: unknown }).require,
      process: typeof (window as unknown as { process?: unknown }).process,
      bridge: Object.keys(window.securec ?? {}).sort(),
    }));
    expect(surface.require).toBe('undefined');
    expect(surface.process).toBe('undefined');
    expect(surface.bridge).toEqual([
      'enterExamMode', 'eventQueueLoad', 'eventQueueSave', 'getAppInfo', 'leaveExamMode', 'onSecuritySignal', 'quit',
      'recoveryClear', 'recoveryLoad', 'recoveryMarkAcknowledged', 'recoverySave', 'runPreflight', 'setFontZoom',
      'setServerUrl', 'startOidc',
    ]);

    await signIn(page, 'CS001');
    await expect(page.getByText('Demo Student 01')).toBeVisible();
    await enterWaitingRoom(page);
    await expect(page.getByTestId('waiting-status')).toContainText('checked in');
    await expect(page.getByTestId('exam-screen')).toHaveCount(0); // no questions before the start

    await staffPost(staff, `/exams/${staff.examId}/start`);
    await expect(page.getByTestId('exam-screen')).toBeVisible({ timeout: 40_000 });
    await expect(page.getByTestId('exam-mode')).toContainText('Active');
    await expect(page.getByTestId('countdown')).toContainText(/1:2\d:\d\d/);
    await expect(page.getByTestId('question-Q1')).toContainText('Grade from marks');
    await expect(page.getByTestId('question-Q5')).toContainText('Palindrome check');

    // The window cannot open others and cannot reach other hosts.
    // (Navigating the window itself away is attempted at the very end of this test.)
    expect(await page.evaluate(() => window.open('https://example.com/') === null)).toBe(true);
    expect(await page.evaluate(() => fetch('https://example.com/').then(() => 'reached', () => 'blocked'))).toBe('blocked');
    expect(app.windows()).toHaveLength(1);

    // Write a program by typing, as a student would; it is saved without being asked.
    await typeProgram(page, GRADE_PROGRAM);
    await expect(page.getByTestId('autosave')).toContainText('Saved', { timeout: 30_000 });
    const row = await sessionRow(staff, 'CS001');
    const sessionId = String(row.id);
    expect(await latestSource(staff, sessionId)).toContain('puts("INVALID")');

    // Compile and run on the worker: sample tests, then custom standard input.
    await page.getByTestId('run-samples').click();
    await expect(page.getByTestId('run-status')).toContainText('2 of 2 sample tests passed', { timeout: 90_000 });
    await page.getByTestId('stdin').fill('95\n');
    await page.getByTestId('run').click();
    await expect(page.getByTestId('run-status')).toContainText('Ran successfully', { timeout: 90_000 });
    await expect(page.getByTestId('stdout')).toHaveText(/^A\s*$/);

    // A paste carrying outside text is blocked, the student is told, and the server has a record.
    await page.locator('[data-testid="code-editor"] textarea').first().focus();
    const pasteCancelled = await page.evaluate(() => {
      const target = document.activeElement as HTMLElement;
      const data = new DataTransfer();
      data.setData('text/plain', 'int pasted_from_outside = 1;');
      const event = new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true });
      target.dispatchEvent(event);
      return event.defaultPrevented;
    });
    expect(pasteCancelled).toBe(true);
    await expect(page.getByTestId('warning-dialog')).toContainText('not permitted', { timeout: 20_000 });
    await page.getByRole('button', { name: 'I understand' }).click();
    await expect
      .poll(async () => (await detail(staff, sessionId)).session.paste_block_count, { timeout: 20_000 })
      .toBe(1);
    const pasteEvent = (await detail(staff, sessionId)).events.find((e) => e.category === 'EXTERNAL_PASTE_BLOCKED');
    expect(pasteEvent?.details).toMatchObject({ blocked: true, length: 28, target: 'editor' });
    expect(JSON.stringify(pasteEvent)).not.toContain('pasted_from_outside');
    await page.getByTestId('save').click();
    expect(await latestSource(staff, sessionId)).not.toContain('pasted_from_outside');

    // Dropping a file onto the editor is refused as well.
    const dropCancelled = await page.evaluate(() => {
      const target = document.querySelector('[data-testid="code-editor"]') as HTMLElement;
      const event = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: new DataTransfer() });
      target.dispatchEvent(event);
      return event.defaultPrevented;
    });
    expect(dropCancelled).toBe(true);

    // Losing focus suspends input at once; the classified event reaches the server.
    await app.evaluate(({ BrowserWindow }) => {
      BrowserWindow.getAllWindows()[0]?.emit('blur');
    });
    await expect(page.getByTestId('lock-overlay')).toContainText('lost focus');
    await expect
      .poll(
        async () =>
          (await detail(staff, sessionId)).events.filter((e) => e.category === 'EXAM_FOCUS_LOST' || e.category === 'APPLICATION_SWITCH_CONFIRMED').length,
        { timeout: 30_000 },
      )
      .toBe(1);
    const focusEvent = (await detail(staff, sessionId)).events.find(
      (e) => e.category === 'EXAM_FOCUS_LOST' || e.category === 'APPLICATION_SWITCH_CONFIRMED',
    );
    expect(typeof focusEvent?.details.classification).toBe('string');
    // The standard policy warns; it does not end the examination.
    expect(['WARN_CONTINUE', 'WARN_SUSPEND']).toContain(focusEvent?.enforcement_action);
    await app.evaluate(({ BrowserWindow }) => {
      BrowserWindow.getAllWindows()[0]?.emit('focus');
    });
    const notice = page.getByTestId('warning-dialog');
    await notice.waitFor({ state: 'visible', timeout: 15_000 }).catch(() => undefined);
    if (await notice.isVisible()) await page.getByRole('button', { name: 'I understand' }).click();
    await expect(page.getByTestId('lock-overlay')).toHaveCount(0, { timeout: 20_000 });
    expect((await detail(staff, sessionId)).session.state).toBe('EXAM_ACTIVE');

    // Transparency: the student can read what was recorded and put an objection on the record.
    await page.getByTestId('open-records').click();
    const records = page.getByTestId('records-dialog');
    await expect(records.getByTestId('records-list')).toContainText('paste or drop of outside content was blocked', { timeout: 20_000 });
    const pasteRecord = records.locator('li', { hasText: 'paste or drop of outside content was blocked' });
    await pasteRecord.getByTestId('objection-open').click();
    await expect(pasteRecord.getByTestId('objection-send')).toBeDisabled(); // nothing written yet
    await pasteRecord.getByTestId('objection-text').pressSequentially('I pressed the shortcut by habit; nothing was inserted.');
    await pasteRecord.getByTestId('objection-send').click();
    await expect(pasteRecord).toContainText('Your objection has been recorded', { timeout: 20_000 });
    await records.getByRole('button', { name: 'Close' }).click();
    await expect(records).toHaveCount(0);
    // The reviewing member of staff sees it attached to that incident, in the student's words.
    const incidentList = await staffGet<{ id: string; category: string }[]>(staff, `/exams/${staff.examId}/incidents`);
    const pasteIncident = incidentList.find((incident) => incident.category === 'EXTERNAL_PASTE_BLOCKED');
    expect(pasteIncident).toBeTruthy();
    const reviewed = await staffGet<{ reviews: { decision: string; notes: string }[] }>(staff, `/incidents/${pasteIncident?.id}`);
    expect(reviewed.reviews).toEqual([
      expect.objectContaining({ decision: 'CONTESTED_BY_STUDENT', notes: 'I pressed the shortcut by habit; nothing was inserted.' }),
    ]);

    // Final submission: nothing is called submitted until the server confirms it.
    await page.getByTestId('final-submit').click();
    await page.getByTestId('confirm-submit').click();
    await expect(page.getByTestId('finished-screen')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('receipt-status')).toContainText('server has confirmed your submission');
    await expect(page.getByTestId('receipt-code')).toHaveText(/^[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/);
    await expect(page.getByTestId('released')).toContainText('monitoring has stopped');

    // The server holds exactly what was typed, and its evaluation (hidden cases included) passes.
    type Row = { roll_number: string; question: string; file_id: string; compile_status: string; tests_passed: number | null; tests_total: number | null };
    const submitted = async () =>
      (await staffGet<Row[]>(staff, `/exams/${staff.examId}/submissions?q=CS001`)).find((r) => r.question === 'Q1') as Row;
    // The evaluation job runs after submission; wait for its verdict, not just the compile status.
    await expect.poll(async () => (await submitted()).tests_total, { timeout: 120_000 }).not.toBeNull();
    const file = await submitted();
    expect(file.compile_status).toBe('SUCCESS');
    expect(file.tests_passed).toBe(file.tests_total);
    expect(file.tests_total).toBeGreaterThan(5);
    const stored = await staffGet<{ source: string }>(staff, `/submission-files/${file.file_id}`);
    expect(stored.source).toContain('puts("INVALID")');

    // Monitoring has ended: a later focus change produces no further event.
    const before = (await detail(staff, sessionId)).events.length;
    await app.evaluate(({ BrowserWindow }) => {
      BrowserWindow.getAllWindows()[0]?.emit('blur');
    });
    await page.waitForTimeout(4000);
    expect((await detail(staff, sessionId)).events.length).toBe(before);

    // Last, because a refused navigation leaves the test driver waiting on the page:
    // the window cannot be sent to another site. The address is read from the main process.
    await app.evaluate(({ BrowserWindow }) => {
      void BrowserWindow.getAllWindows()[0]?.webContents.executeJavaScript("window.location.href = 'https://example.com/'; 0");
    });
    await new Promise((resolve) => setTimeout(resolve, 1500));
    const address = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.webContents.getURL() ?? '');
    expect(address).toMatch(/^app:\/\/securec\//);
  } finally {
    await closeApp(app);
  }
});

test('work survives a network outage and a crash; re-entry and emergency exit need authorisation', async () => {
  let { app, page, userData } = await launch();
  try {
    await signIn(page, 'CS002');
    await enterWaitingRoom(page);
    // If this scenario runs on its own the examination has not been started yet.
    const exam = await staffGet<{ status: string }>(staff, `/exams/${staff.examId}`);
    if (exam.status === 'PUBLISHED') await staffPost(staff, `/exams/${staff.examId}/start`);
    await expect(page.getByTestId('exam-screen')).toBeVisible({ timeout: 40_000 });
    const sessionId = String((await sessionRow(staff, 'CS002')).id);
    const deadline = (await detail(staff, sessionId)).session.deadline_at;

    // --- network outage ---
    await setOutage(app, true);
    await typeProgram(page, GRADE_PROGRAM); // typed while the connection is failing
    await expect(page.getByTestId('connection')).toContainText('Offline', { timeout: 40_000 });
    await expect(page.getByTestId('lock-overlay')).toContainText('Connection lost'); // strict connectivity: editing pauses
    await expect(page.getByTestId('autosave')).not.toContainText(/^.*Autosave\s*Saved$/); // not claimed as saved on the server
    expect(await latestSource(staff, sessionId)).not.toContain('puts("INVALID")');

    await setOutage(app, false);
    await expect(page.getByTestId('connection')).toContainText('Connected', { timeout: 40_000 });
    await expect(page.getByTestId('lock-overlay')).toHaveCount(0, { timeout: 20_000 });
    await expect.poll(() => latestSource(staff, sessionId), { timeout: 30_000 }).toContain('puts("INVALID")');
    // A network interruption is recorded as an operational fact, not as a violation.
    expect((await detail(staff, sessionId)).session.state).toBe('EXAM_ACTIVE');

    // --- crash ---
    // End every process of the application at once, with no chance to save or tidy up.
    killTree(app.process().pid);
    await new Promise((resolve) => setTimeout(resolve, 2500));
    ({ app, page } = await launch(userData));
    await signIn(page, 'CS002');
    await page.getByLabel('Examination access code').fill('DEMO26');
    await page.getByRole('button', { name: 'Join' }).click();
    // The student cannot simply carry on: an invigilator has to authorise it.
    await expect(page.getByTestId('lock-overlay')).toContainText('Waiting for an invigilator', { timeout: 40_000 });
    await expect(page.getByTestId('exam-mode')).toContainText('Not active');
    expect((await detail(staff, sessionId)).session.state).toBe('RECOVERY_PENDING');

    await staffPost(staff, `/sessions/${sessionId}/approve-recovery`, { reason: 'Laptop crashed; verified in person' });
    await expect(page.getByTestId('lock-overlay')).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByTestId('exam-mode')).toContainText('Active', { timeout: 20_000 });
    // The restart did not move the deadline.
    expect((await detail(staff, sessionId)).session.deadline_at).toBe(deadline);
    // The code is back in the editor: it still passes the sample tests.
    await page.getByTestId('run-samples').click();
    await expect(page.getByTestId('run-status')).toContainText('2 of 2 sample tests passed', { timeout: 90_000 });

    // --- emergency exit ---
    await page.getByTestId('emergency-exit').click();
    await expect(page.getByTestId('exit-dialog')).toContainText('an invigilator must authorise you');
    await page.getByTestId('confirm-exit').click();
    await expect(page.getByRole('heading', { name: 'You have left the examination' })).toBeVisible({ timeout: 20_000 });
    const afterExit = await detail(staff, sessionId);
    expect(afterExit.session.state).toBe('RECOVERY_PENDING');
    expect(afterExit.events.map((e) => e.category)).toContain('EMERGENCY_EXIT');

    await page.getByRole('button', { name: 'Return to the examination' }).click();
    await expect(page.getByTestId('lock-overlay')).toContainText('Waiting for an invigilator', { timeout: 30_000 });
    await staffPost(staff, `/sessions/${sessionId}/approve-recovery`, { reason: 'Returned from a break' });
    await expect(page.getByTestId('lock-overlay')).toHaveCount(0, { timeout: 30_000 });

    await page.getByTestId('final-submit').click();
    await page.getByTestId('confirm-submit').click();
    await expect(page.getByTestId('receipt-status')).toContainText('server has confirmed your submission', { timeout: 30_000 });
  } finally {
    await closeApp(app);
  }
});
