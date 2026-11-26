import { expect, test, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { openExam, openTab, signIn, signInToExaminations, SOLUTION_ONE, SOLUTION_TWO, Student, tabs, watchForProblems } from './support';

/**
 * Everything the portal does with a running examination, against the real
 * backend. Students are driven through the public API as the desktop client
 * would; staff use the portal. Runs after 01-portal.spec.ts, which starts the
 * practice examination. The tests share one database and run in order.
 */

test.describe.configure({ mode: 'serial' });

/** The question both students answer, as the instructor's question list names it. */
let answeredQuestion = { id: '', title: '' };
/** The one-time password of the account created by the administrator. */
let newAccount = { email: 'e2e.invigilator@college.edu', password: '' };

const monitorTable = (page: Page) => page.getByRole('table', { name: 'Students in this examination, updated live' });

test('live monitoring: students join, alerts and assistance arrive, staff act on a session', async ({ page, request }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');
  await openExam(page);
  await openTab(page, 'Monitor');
  await expect(page.getByTestId('connection-state')).toContainText('Live');
  await expect(page.getByTestId('counter-not_joined')).toContainText('20');

  // ----- two students join and start writing; the table and counters follow without a reload -----
  const one = new Student(request, 'CS001');
  const two = new Student(request, 'CS002');
  expect(await one.enter()).toBe('EXAM_ACTIVE');
  expect(await two.enter()).toBe('EXAM_ACTIVE');
  const paper = await one.paper();
  expect(paper).toHaveLength(5);
  answeredQuestion = { id: paper[0]!.id, title: paper[0]!.title };
  await one.save(answeredQuestion.id, SOLUTION_ONE);
  await two.save(answeredQuestion.id, SOLUTION_TWO);
  await one.heartbeat();
  await two.heartbeat();

  const table = monitorTable(page);
  await expect(table.getByRole('row', { name: /CS001/ })).toContainText('Writing');
  await expect(table.getByRole('row', { name: /CS002/ })).toContainText('Writing');
  await expect(table.getByRole('row', { name: /CS001/ })).toContainText('windows');
  await expect(table.getByRole('row', { name: /CS001/ })).toContainText('Online');
  await expect(table.getByRole('row', { name: /CS001/ })).not.toContainText('Nothing saved');
  await expect(table.getByRole('row', { name: /CS003/ })).toContainText('Not joined');
  await expect(page.getByTestId('counter-writing')).toContainText('2');
  await expect(page.getByTestId('counter-not_joined')).toContainText('18');

  // ----- search, filter, sort, paginate -----
  await page.getByLabel('Search', { exact: true }).fill('cs002');
  await expect(page.getByText('1 of 20 students match the filters.')).toBeVisible();
  await expect(table.getByRole('row')).toHaveCount(2);
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await page.getByLabel('Session status').selectOption('EXAM_ACTIVE');
  await expect(page.getByText('2 of 20 students match the filters.')).toBeVisible();
  await page.getByLabel('Session status').selectOption('');
  await page.getByLabel('Group').selectOption({ label: 'B' });
  await expect(page.getByText('10 of 20 students match the filters.')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await page.getByLabel('Rows per page').selectOption('25');
  await expect(page.getByText('Showing 1–20 of 20 students')).toBeVisible();
  const rollHeader = table.getByRole('columnheader', { name: /Roll number/ });
  await expect(rollHeader).toHaveAttribute('aria-sort', 'ascending');
  await rollHeader.getByRole('button').click();
  await expect(rollHeader).toHaveAttribute('aria-sort', 'descending');
  await expect(table.getByRole('row').nth(1)).toContainText('CS020');
  await rollHeader.getByRole('button').click();
  await expect(table.getByRole('row').nth(1)).toContainText('CS001');

  // ----- a security event arrives as an alert, live, and is announced to screen readers -----
  await one.event('EXAM_FOCUS_LOST');
  const alerts = page.getByRole('list', { name: 'Alerts, newest first' });
  const newest = alerts.getByRole('listitem').first();
  await expect(newest).toContainText('Exam focus lost');
  await expect(newest).toContainText('CS001');
  await expect(newest).toContainText('Severity');
  await expect(newest).toContainText('Confidence');
  await expect(page.locator('[aria-live="polite"]').filter({ hasText: /New alert\. CS001/ })).toHaveCount(1);
  await expect(table.getByRole('row', { name: /CS001/ })).toContainText('1 open');
  await page.getByLabel('Incidents', { exact: true }).selectOption('open');
  await expect(page.getByText('1 of 20 students match the filters.')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();

  // ----- a request for help appears and is answered -----
  await one.askForHelp('My keyboard stopped working');
  await expect(page.getByText('My keyboard stopped working')).toBeVisible();
  await page.getByRole('button', { name: 'Respond to Demo Student 01' }).click();
  const respond = page.getByRole('dialog', { name: 'Respond to Demo Student 01' });
  await respond.getByLabel('Reply').fill('An invigilator is coming to your desk.');
  await respond.getByRole('button', { name: 'Resolve' }).click();
  await expect(page.getByText('Request resolved.')).toBeVisible();
  await expect(page.getByText('Every request has been resolved.')).toBeVisible();

  // ----- an announcement to everyone, behind a confirmation -----
  await page.getByLabel('Message', { exact: true }).fill('Ten minutes remain.');
  await page.getByRole('button', { name: 'Send announcement' }).click();
  const announce = page.getByRole('dialog', { name: /Send this announcement to every student/ });
  await expect(announce).toContainText('Ten minutes remain.');
  await announce.getByRole('button', { name: 'Send announcement' }).click();
  await expect(page.getByText('Announcement sent.')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Recent announcements' })).toBeVisible();

  // ----- the student's record -----
  await table.getByRole('link', { name: 'CS001' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'CS001 · Demo Student 01' })).toBeVisible();
  await expect(page.getByRole('table', { name: 'State transitions' }).getByRole('row').nth(3)).toBeVisible();
  await expect(page.getByRole('table', { name: 'Capability and preflight results' })).toContainText('Kiosk mode');
  await expect(page.getByRole('table', { name: 'Incidents of this session' })).toContainText('Exam focus lost');
  // Event details from the client are shown as text, never as markup.
  await expect(page.getByRole('table', { name: 'Security events of this session' })).toContainText('<b>not markup</b>');
  await expect(page.locator('main b')).toHaveCount(0);

  // Code is not loaded until someone asks for it, because every view is audited.
  await expect(page.getByRole('region', { name: /^Source code:/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'View code', exact: true }).click();
  await expect(page.getByRole('region', { name: /^Source code: CS001/ }).first()).toContainText('int total_of(int count)');

  // Message: the text is required.
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  const message = page.getByRole('dialog', { name: 'Send a message to Demo Student 01' });
  await message.getByRole('button', { name: 'Send message' }).click();
  await expect(message.getByText('Message is required.')).toBeVisible();
  await message.getByLabel('Message').fill('Please raise your hand if you need help.');
  await message.getByRole('button', { name: 'Send message' }).click();
  await expect(page.getByText('Message sent.')).toBeVisible();

  // Suspend needs a reason; then resume.
  await page.getByRole('button', { name: 'Suspend', exact: true }).click();
  const suspend = page.getByRole('dialog', { name: 'Suspend Demo Student 01?' });
  await suspend.getByRole('button', { name: 'Suspend session' }).click();
  await expect(suspend.getByText('Reason is required.')).toBeVisible();
  await suspend.getByLabel('Reason').fill('Phone seen on the desk');
  await suspend.getByRole('button', { name: 'Suspend session' }).click();
  await expect(page.getByText('Session suspended.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Resume', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Suspend', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Resume', exact: true }).click();
  await page.getByRole('dialog', { name: 'Resume the session of Demo Student 01?' }).getByRole('button', { name: 'Resume session' }).click();
  await expect(page.getByText('Session resumed.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Suspend', exact: true })).toBeVisible();

  // ----- both students submit; the monitor shows it -----
  await one.submit({ [answeredQuestion.id]: SOLUTION_ONE });
  await two.submit({ [answeredQuestion.id]: SOLUTION_TWO });
  await page.getByRole('link', { name: 'Back to the monitor' }).click();
  await expect(monitorTable(page).getByRole('row', { name: /CS001/ })).toContainText('Submitted');
  await expect(page.getByTestId('counter-submitted')).toContainText('2');
  await expect(page.getByTestId('counter-writing')).toContainText('0');

  expect(problems).toEqual([]);
});

test('incidents: filter, open, read the events and record a review', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');
  await openExam(page);
  await openTab(page, 'Incidents');

  const list = page.getByRole('table', { name: 'Incidents of this examination' });
  await expect(list.getByRole('row', { name: /CS001/ }).first()).toContainText('Exam focus lost');
  await page.getByLabel('Severity').selectOption('HIGH');
  await expect(page.getByText('No incidents match these filters')).toBeVisible();
  await page.getByLabel('Severity').selectOption('');
  await page.getByLabel('Category').selectOption('EXAM_FOCUS_LOST');
  await list.getByRole('link', { name: 'Exam focus lost' }).first().click();

  const detail = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Incident detail' }) });
  await expect(detail).toContainText('CS001 · Demo Student 01');
  await expect(detail.getByRole('heading', { name: /^Events \(\d+\)$/ })).toBeVisible();
  // Severity and confidence are separate, labelled fields on every event.
  const event = detail.getByRole('listitem').filter({ hasText: 'Detected by' }).first();
  await expect(event.getByText('Severity:', { exact: true })).toBeVisible();
  await expect(event.getByText('Confidence:', { exact: true })).toBeVisible();
  await expect(detail.getByText('No one has reviewed this incident yet.')).toBeVisible();

  // FALSE_POSITIVE needs at least ten characters of notes: refused here before the server is asked.
  await detail.getByLabel('Decision').selectOption('FALSE_POSITIVE');
  await detail.getByLabel('Notes').fill('too short');
  await detail.getByRole('button', { name: 'Record review' }).click();
  await expect(detail.getByText('Explain this decision in at least 10 characters.')).toBeVisible();
  await detail.getByLabel('Notes').fill('The student was answering the invigilator at the desk.');
  await detail.getByRole('button', { name: 'Record review' }).click();
  await expect(page.getByText(/Review recorded\./)).toBeVisible();
  await expect(detail.getByRole('heading', { name: 'Review history (1)' })).toBeVisible();
  await expect(detail).toContainText('False positive');
  await expect(detail).toContainText('The student was answering the invigilator at the desk.');

  await detail.getByRole('button', { name: 'Close detail' }).click();
  await expect(page.getByRole('heading', { name: 'Incident detail' })).toHaveCount(0);

  expect(problems).toEqual([]);
});

test('submissions: table, code view, marks, downloads and exports', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');
  await openExam(page);
  await openTab(page, 'Submissions');

  // Two students, five questions each: ten submitted files.
  await expect(page.getByText('Showing 1–10 of 10 files')).toBeVisible();
  const table = page.getByRole('table', { name: 'Submitted files' });
  for (const column of ['Timestamp', 'Name', 'Roll number', 'Email', 'Group', 'Question', 'Compilation', 'Submission', 'Marks']) {
    await expect(table.getByRole('columnheader', { name: new RegExp(`^${column}`) })).toBeVisible();
  }
  await expect(table.getByRole('row', { name: /CS001/ }).first()).toContainText('cs001@college.edu');
  await expect(table.getByRole('row', { name: /CS001/ }).first()).toContainText('Submitted by student');

  await page.getByLabel('Search', { exact: true }).fill('CS002');
  await expect(page.getByText('Showing 1–5 of 5 files')).toBeVisible();
  await page.getByLabel('Search', { exact: true }).fill('');
  await page.getByLabel('Question', { exact: true }).selectOption('Q1');
  await expect(page.getByText('Showing 1–2 of 2 files')).toBeVisible();

  // ----- view code and record marks -----
  await page.getByRole('button', { name: 'View code of CS001, Q1' }).click();
  const file = page.getByRole('dialog', { name: /CS001 · Demo Student 01: Q1/ });
  await expect(file.getByRole('region', { name: /^Source code: CS001/ })).toContainText('int total_of(int count)');
  await file.getByLabel('Marks awarded').fill('999');
  await file.getByRole('button', { name: 'Save marks' }).click();
  // The server knows what the question carries and says so.
  await expect(file.getByRole('alert')).toContainText(/This question carries \d+ marks/);
  await file.getByLabel('Marks awarded').fill('7.5');
  await file.getByLabel('Evaluator notes').fill('Correct approach, misses negative input.');
  await file.getByRole('button', { name: 'Save marks' }).click();
  await expect(page.getByText('Marks saved.')).toBeVisible();
  await file.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(table.getByRole('row', { name: /CS001/ })).toContainText('7.5');

  // ----- downloads are fetched with the bearer header and saved from memory -----
  const expectDownload = async (trigger: () => Promise<void>, name: RegExp) => {
    const [download] = await Promise.all([page.waitForEvent('download'), trigger()]);
    expect(download.suggestedFilename()).toMatch(name);
    expect(download.url()).toMatch(/^blob:/);
    return download;
  };
  const source = await expectDownload(() => page.getByRole('button', { name: 'Download the source of CS001, Q1' }).click(), /^CS001_Q1\.c$/);
  expect(await readFile(await source.path(), 'utf-8')).toContain('int total_of(int count)');
  await expectDownload(() => page.getByRole('button', { name: 'Download every file of CS001 as a ZIP' }).click(), /CS001\.zip$/);
  await expectDownload(() => page.getByRole('button', { name: 'All submissions (ZIP)' }).click(), /_all\.zip$/);
  await expectDownload(() => page.getByRole('button', { name: 'Summary (CSV)' }).click(), /_summary\.csv$/);
  await expectDownload(() => page.getByRole('button', { name: 'Summary (XLSX)' }).click(), /_summary\.xlsx$/);
  await expectDownload(() => page.getByRole('button', { name: 'Incident report (CSV)' }).click(), /_incidents\.csv$/);
  await page.getByLabel('Group').selectOption({ label: 'A' });
  await expectDownload(() => page.getByRole('button', { name: 'Group A (ZIP)' }).click(), /Group_A\.zip$/);

  // ----- similarity: candidates, never findings -----
  await openTab(page, 'Similarity');
  await expect(page.getByText('Similarity scores are candidates for human review, not findings').first()).toBeVisible();
  await page.getByLabel('Question').selectOption(answeredQuestion.id);
  await page.getByLabel(/Report pairs scoring at least/).fill('10');
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(page.getByText(/Analysis finished: 1 candidate pair\./)).toBeVisible();
  const pairs = page.getByRole('table', { name: 'Candidate pairs for review' });
  await expect(pairs.getByRole('row').nth(1)).toContainText('CS001');
  await expect(pairs.getByRole('row').nth(1)).toContainText('CS002');
  await expect(pairs.getByRole('row').nth(1)).toContainText(/Enough code to compare|Unreliable/);
  await page.getByRole('button', { name: /^Compare CS00[12] with CS00[12] side by side$/ }).click();
  await expect(page.getByText(/^Matching lines: \d/)).toHaveCount(2);
  await expect(page.getByRole('region', { name: /^Source code: CS001/ })).toContainText('total_of');
  await expect(page.getByRole('region', { name: /^Source code: CS002/ })).toContainText('add_up');
  // The notice is repeated beside the comparison itself.
  await expect(page.getByText('Similarity scores are candidates for human review, not findings')).toHaveCount(2);
  await expect(page.getByRole('table', { name: 'Similarity reports' }).getByRole('row')).toHaveCount(2);

  expect(problems).toEqual([]);
});

test('instructor reinstates a submitted session, finalises it and creates a recovery submission', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');
  await openExam(page);
  await openTab(page, 'Monitor');
  await monitorTable(page).getByRole('link', { name: 'CS002' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'CS002 · Demo Student 02' })).toBeVisible();
  // A submitted session offers reinstatement and recovery, not suspension.
  await expect(page.getByRole('button', { name: 'Suspend', exact: true })).toHaveCount(0);

  // ----- reinstate: a reason is required -----
  await page.getByRole('button', { name: 'Reinstate', exact: true }).click();
  const reinstate = page.getByRole('dialog', { name: 'Reopen the examination of Demo Student 02?' });
  await reinstate.getByLabel('Reason').fill('ok');
  await reinstate.getByRole('button', { name: 'Reinstate session' }).click();
  await expect(reinstate.getByText('Enter at least 3 characters.')).toBeVisible();
  await reinstate.getByLabel('Reason').fill('Submitted by mistake with an hour left');
  await reinstate.getByRole('button', { name: 'Reinstate session' }).click();
  await expect(page.getByText('Session reinstated.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Finalise', exact: true })).toBeVisible();
  await expect(page.getByRole('table', { name: 'State transitions' })).toContainText('Reinstated: Submitted by mistake with an hour left');

  // ----- finalise -----
  await page.getByRole('button', { name: 'Finalise', exact: true }).click();
  const finalise = page.getByRole('dialog', { name: 'Finalise the examination of Demo Student 02?' });
  await finalise.getByLabel('Reason').fill('Left the room without returning');
  await finalise.getByRole('button', { name: 'Finalise session' }).click();
  await expect(page.getByText('Session finalised.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Recovery submission' })).toBeVisible();
  await expect(page.getByRole('table', { name: 'Submissions of this session' })).toContainText('Finalised by staff');

  // ----- recovery submission: choose a stored revision and give a reason -----
  await page.getByRole('button', { name: 'Recovery submission' }).click();
  const recovery = page.getByRole('dialog', { name: 'Recovery submission for Demo Student 02' });
  await expect(recovery.getByRole('radio')).toHaveCount(0);
  await recovery.getByRole('button', { name: 'Load stored revisions' }).click();
  await expect(recovery.getByRole('group').first()).toBeVisible();
  await recovery.getByRole('button', { name: 'Create recovery submission' }).click();
  await expect(recovery.getByText('Choose a revision for at least one question.')).toBeVisible();
  await expect(recovery.getByText('Enter a reason of at least 3 characters.')).toBeVisible();
  await recovery.getByRole('button', { name: /^Show revision \d+ of Q1$/ }).first().click();
  await expect(recovery.getByRole('region', { name: /^Source code: revision/ })).toContainText('add_up');
  await recovery.getByRole('radio', { name: /^Revision \d+/ }).first().check();
  await recovery.getByLabel('Reason').fill('Network failure at the deadline, confirmed by the invigilator');
  await recovery.getByRole('button', { name: 'Create recovery submission' }).click();
  await expect(page.getByText(/Recovery submission created\. Receipt /)).toBeVisible();
  const submissions = page.getByRole('table', { name: 'Submissions of this session' });
  await expect(submissions).toContainText('Recovery submission');
  // The earlier submissions are kept and marked as superseded; exactly one is current.
  await expect(submissions.getByRole('cell', { name: 'Superseded', exact: true })).toHaveCount(2);
  await expect(submissions.getByRole('cell', { name: 'Current', exact: true })).toHaveCount(1);

  expect(problems).toEqual([]);
});

test('extensions, waivers, policy validation, staff and the audit trail', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');
  await openExam(page);

  // ----- additional time -----
  await openTab(page, 'Extensions and exceptions');
  const extension = page.locator('form').filter({ has: page.getByRole('heading', { name: 'Grant additional time' }) });
  await extension.getByRole('button', { name: 'Grant additional time' }).click();
  await expect(extension.getByText('Choose a student.')).toBeVisible();
  await expect(extension.getByText('Enter a reason of at least 3 characters.')).toBeVisible();
  await extension.getByLabel('Find student').fill('CS020');
  await extension.getByLabel(/^Student/).selectOption({ label: 'CS020 · Demo Student 20 (B)' });
  await extension.getByLabel('Additional minutes').fill('15');
  await extension.getByLabel('Reason').fill('Approved accommodation');
  await extension.getByRole('button', { name: 'Grant additional time' }).click();
  await expect(page.getByText(/Additional time granted\./)).toBeVisible();
  await expect(page.getByRole('table', { name: 'Additional-time allowances' }).getByRole('row', { name: /CS020/ })).toContainText('15');

  // ----- a preflight waiver -----
  const waiver = page.locator('form').filter({ has: page.getByRole('heading', { name: 'Grant a waiver' }) });
  await waiver.getByLabel('Find student').fill('CS019');
  await waiver.getByLabel(/^Student/).selectOption({ label: 'CS019 · Demo Student 19 (B)' });
  await waiver.getByLabel('Check to waive').selectOption('kiosk_mode');
  await waiver.getByLabel('Reason').fill('Institution-inspected laptop without kiosk support');
  await waiver.getByRole('button', { name: 'Grant waiver' }).click();
  await expect(page.getByText(/Waiver granted\./)).toBeVisible();
  await expect(page.getByRole('table', { name: 'Preflight waivers' }).getByRole('row', { name: /CS019/ })).toContainText('Kiosk mode');

  // ----- policy: advisory categories offer one action; the server's validation problems are listed -----
  await openTab(page, 'Policy');
  await expect(page.getByLabel('Preset')).toHaveValue(/MONITOR|STANDARD|STRICT|CUSTOM/);
  // An advisory category is only ever recorded: nothing else is offered for it, and the form says why.
  const advisory = page.getByLabel('Unusual code insertion');
  await expect(advisory).toHaveValue('MONITOR_ONLY');
  await expect(advisory.locator('option')).toHaveText(['Record only']);
  await expect(page.locator('#policy-action-UNUSUAL_CODE_INSERTION-hint')).toHaveText('Advisory: recorded for reviewers, never enforced.');
  // A category the server enforces offers every action, and changing one makes the policy custom.
  const enforceable = page.getByLabel('Exam focus lost');
  await expect(enforceable.locator('option')).toHaveCount(5);
  const before = await enforceable.inputValue();
  await enforceable.selectOption(before === 'WARN_SUSPEND' ? 'WARN_CONTINUE' : 'WARN_SUSPEND');
  await expect(page.getByLabel('Preset')).toHaveValue('CUSTOM');
  await expect(page.getByText('You have unsaved changes.')).toBeVisible();
  // The server does not rely on the form. A request that enforces an advisory category anyway, as a
  // modified or outdated client could send, is refused, and the portal lists the server's problems.
  // The request is altered on its way out; the response is the real server's.
  const policyRequests = '**/exams/*/policy';
  await page.route(policyRequests, async (route) => {
    const outgoing = route.request();
    if (outgoing.method() !== 'PUT') {
      await route.continue();
      return;
    }
    const body = outgoing.postDataJSON() as { enforcement?: Record<string, string> };
    const altered = { ...body, enforcement: { ...body.enforcement, UNUSUAL_CODE_INSERTION: 'WARN_CONTINUE' } };
    await route.continue({ postData: JSON.stringify(altered) });
  });
  await page.getByRole('button', { name: 'Save policy' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'The policy is not valid' })).toContainText('advisory and can only be MONITOR_ONLY');
  await page.unroute(policyRequests);
  await page.getByRole('button', { name: 'Discard changes' }).click();
  await expect(enforceable).toHaveValue(before);
  // A client-side check: the unstable time must be below the disconnect time.
  await page.getByLabel('Show as unstable after (s)').fill('40');
  await page.getByLabel('Show as disconnected after (s)').fill('30');
  await expect(page.getByText('The unstable time must be less than the disconnect time.')).toBeVisible();
  await page.getByRole('button', { name: 'Discard changes' }).click();
  await page.getByLabel('Warnings before suspension').fill('3');
  await page.getByRole('button', { name: 'Save policy' }).click();
  await expect(page.getByText('Policy saved.')).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('Warnings before suspension')).toHaveValue('3');

  // ----- staff -----
  await openTab(page, 'Staff');
  const staff = page.getByRole('table', { name: 'Staff assigned to this examination' });
  await expect(staff.getByRole('row', { name: /Ines Invigilator/ })).toContainText('Invigilator');
  await expect(staff.getByRole('row', { name: /Tara Assistant/ })).toContainText('Teaching assistant');
  await expect(staff.getByRole('row', { name: /Idris Invigilator/ })).toContainText('No finalising');
  await page.getByRole('button', { name: 'Change the assignment of Idris Invigilator' }).click();
  const change = page.getByRole('dialog', { name: 'Change the assignment of Idris Invigilator' });
  await change.getByLabel('May finalise a session').check();
  await change.getByLabel('Limit to one group').selectOption({ label: 'B (10 students)' });
  await change.getByRole('button', { name: 'Save assignment' }).click();
  await expect(page.getByText('Assignment updated.')).toBeVisible();
  await expect(staff.getByRole('row', { name: /Idris Invigilator/ })).toContainText('May finalise');
  await expect(staff.getByRole('row', { name: /Idris Invigilator/ })).toContainText('B');
  // Assign someone new: only accounts whose role permits the duty are offered.
  await page.getByRole('button', { name: 'Assign staff' }).click();
  const assign = page.getByRole('dialog', { name: 'Assign staff' });
  await assign.getByLabel('Duty').selectOption('TEACHING_ASSISTANT');
  await assign.getByLabel('Find a staff account').fill('Tomas');
  await expect(assign.getByLabel(/^Staff member/).getByRole('option', { name: /Tomas Assistant/ })).toBeAttached();
  await assign.getByLabel(/^Staff member/).selectOption({ label: 'Tomas Assistant · ta2@college.edu' });
  await assign.getByRole('button', { name: 'Assign', exact: true }).click();
  await expect(page.getByText('Staff member assigned.')).toBeVisible();
  await page.getByRole('button', { name: 'Remove Tomas Assistant from this examination' }).click();
  await page.getByRole('dialog', { name: 'Remove Tomas Assistant from this examination?' }).getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(page.getByText('Tomas Assistant was removed.')).toBeVisible();
  await expect(staff.getByRole('row', { name: /Tomas Assistant/ })).toHaveCount(0);

  // ----- the audit trail has recorded what the earlier tests did -----
  await openTab(page, 'Audit');
  const audit = page.getByRole('table', { name: 'Audit trail of this examination' });
  await expect(audit).toContainText('exam.staff_remove');
  await expect(audit).toContainText('exam.policy_update');
  await expect(audit).toContainText('similarity.run');
  await expect(audit).toContainText('submission.viewed');
  await expect(audit).toContainText('export.zip');
  await expect(audit).toContainText('session.code_viewed');

  expect(problems).toEqual([]);
});

test('a new examination: details, questions, test cases, roster upload, credentials, lifecycle', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'instructor@college.edu');

  // ----- create -----
  await page.getByRole('button', { name: 'Create examination' }).click();
  const create = page.getByRole('dialog', { name: 'Create examination' });
  await create.getByRole('button', { name: 'Create examination' }).click();
  await expect(create.getByText('Choose a course.')).toBeVisible();
  await expect(create.getByText('Enter a name.')).toBeVisible();
  await create.getByLabel('Course').selectOption({ index: 1 });
  await create.getByLabel('Name').fill('E2E quiz');
  await create.getByLabel('Duration in minutes').fill('30');
  await create.getByLabel('Question mode').selectOption('MULTIPLE_SETS');
  await create.getByRole('button', { name: 'Create examination' }).click();
  await expect(page.getByRole('heading', { name: 'E2E quiz', level: 1 })).toBeVisible();
  await expect(page.getByText('Draft', { exact: true })).toBeVisible();
  const firstCode = (await page.getByTestId('access-code').textContent()) ?? '';
  expect(firstCode).toMatch(/^[A-Z0-9]{6}$/);

  // ----- edit details and regenerate the access code with an expiry -----
  await page.getByRole('button', { name: 'Edit details' }).click();
  const edit = page.getByRole('dialog', { name: 'Edit examination details' });
  await edit.getByLabel('Duration in minutes').fill('45');
  await edit.getByLabel('Maximum marks').fill('20');
  await edit.getByRole('button', { name: 'Save details' }).click();
  await expect(page.getByText('Examination details saved.')).toBeVisible();
  await expect(page.getByText('45 min').first()).toBeVisible();
  await page.getByRole('button', { name: 'Regenerate' }).click();
  const regenerate = page.getByRole('dialog', { name: 'Generate a new access code?' });
  await regenerate.getByLabel('Expires after (minutes)').fill('30');
  await regenerate.getByRole('button', { name: 'Generate new code' }).click();
  await expect(page.getByText(/A new access code has been generated/)).toBeVisible();
  await expect(page.getByTestId('access-code')).not.toHaveText(firstCode);
  await expect(page.getByText(/^Expires /)).toBeVisible();

  // Publishing without questions is refused by the server; the dialog shows why and stays open.
  await page.getByRole('button', { name: 'Publish', exact: true }).click();
  const publish = page.getByRole('dialog', { name: 'Publish this examination?' });
  await publish.getByRole('button', { name: 'Publish examination' }).click();
  await expect(publish.getByRole('alert')).toContainText('Add at least one question before publishing');
  await publish.getByRole('button', { name: 'Cancel', exact: true }).click();

  // ----- questions and test cases -----
  await openTab(page, 'Questions');
  await expect(page.getByText('No questions yet')).toBeVisible();
  const addQuestion = async (title: string, setLabel: string) => {
    await page.getByRole('button', { name: 'Add question' }).click();
    const dialog = page.getByRole('dialog', { name: 'Add question' });
    await dialog.getByLabel('Title').fill(title);
    await dialog.getByLabel('Marks').fill('10');
    await dialog.getByLabel('Statement').fill('Read two integers and print their sum.');
    await dialog.getByLabel('Set label').fill(setLabel);
    await dialog.getByRole('button', { name: 'Add question' }).click();
    await expect(page.getByText('Question added.').last()).toBeVisible();
  };
  await addQuestion('Sum two numbers', 'A');
  await addQuestion('Reverse a string', 'B');
  const cards = page.getByRole('heading', { level: 3, name: /^Question \d+\./ });
  await expect(cards).toHaveText(['Question 1. Sum two numbers', 'Question 2. Reverse a string']);
  await expect(page.getByText('Set A', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Add a test case to question 1' }).click();
  let testCase = page.getByRole('dialog', { name: 'Add test case' });
  await testCase.getByLabel('Standard input').fill('1 2\n');
  await testCase.getByLabel('Expected standard output').fill('3\n');
  await testCase.getByLabel('CPU time limit (ms)').fill('50');
  await testCase.getByRole('button', { name: 'Add test case' }).click();
  await expect(testCase.getByText('Enter 100 to 10000, or leave empty.')).toBeVisible();
  await testCase.getByLabel('CPU time limit (ms)').fill('1000');
  await testCase.getByRole('button', { name: 'Add test case' }).click();
  await expect(page.getByText('Test case added.').last()).toBeVisible();
  await page.getByRole('button', { name: 'Add a test case to question 1' }).click();
  testCase = page.getByRole('dialog', { name: 'Add test case' });
  await testCase.getByLabel('Kind').selectOption('HIDDEN');
  await testCase.getByLabel('Output comparison').selectOption('EXACT');
  await testCase.getByLabel('Standard input').fill('40 2\n');
  await testCase.getByLabel('Expected standard output').fill('42\n');
  await testCase.getByRole('button', { name: 'Add test case' }).click();
  const cases = page.getByRole('table', { name: 'Test cases of question 1' });
  await expect(cases.getByRole('row')).toHaveCount(3);
  await expect(cases.getByRole('row').nth(1)).toContainText('Sample');
  await expect(cases.getByRole('row').nth(1)).toContainText('1000 ms');
  await expect(cases.getByRole('row').nth(2)).toContainText('Hidden');
  await expect(cases.getByRole('row').nth(2)).toContainText('Exact');
  await page.getByRole('button', { name: 'Delete test case 2 of question 1' }).click();
  await page.getByRole('dialog', { name: 'Delete test case 2?' }).getByRole('button', { name: 'Delete test case' }).click();
  await expect(cases.getByRole('row')).toHaveCount(2);

  // Edit, reorder, delete.
  await page.getByRole('button', { name: 'Edit question 1: Sum two numbers' }).click();
  const editQuestion = page.getByRole('dialog', { name: 'Edit question: Sum two numbers' });
  await editQuestion.getByLabel('Title').fill('Sum of two integers');
  await editQuestion.getByRole('button', { name: 'Save question' }).click();
  await expect(cards).toHaveText(['Question 1. Sum of two integers', 'Question 2. Reverse a string']);
  await page.getByRole('button', { name: 'Move question 2 up' }).click();
  await expect(cards).toHaveText(['Question 1. Reverse a string', 'Question 2. Sum of two integers']);
  await expect(page.getByRole('button', { name: 'Move question 1 up' })).toBeDisabled();
  await page.reload();
  await expect(cards).toHaveText(['Question 1. Reverse a string', 'Question 2. Sum of two integers']);
  await page.getByRole('button', { name: 'Delete question 1: Reverse a string' }).click();
  await page.getByRole('dialog', { name: 'Delete "Reverse a string"?' }).getByRole('button', { name: 'Delete question' }).click();
  await expect(cards).toHaveText(['Question 1. Sum of two integers']);

  // ----- roster: a file with problems cannot be imported -----
  await openTab(page, 'Roster');
  const bad = ['roll_number,name,email,group', 'E2E001,Asha Rao,e2e001@college.edu,A', 'E2E002,,not-an-email,A', 'E2E001,Bilal Khan,e2e003@college.edu,B'].join('\n');
  await page.locator('#roster-file').setInputFiles({ name: 'roster.csv', mimeType: 'text/csv', buffer: Buffer.from(bad) });
  const preview = page.getByRole('table', { name: 'Roster file preview' });
  await expect(preview.getByRole('row')).toHaveCount(4);
  await expect(page.getByRole('alert').filter({ hasText: 'The file cannot be imported' })).toContainText('2 rows have errors');
  await expect(preview.getByRole('row').nth(2)).toContainText('Error: Name is missing');
  await expect(preview.getByRole('row').nth(2)).toContainText('Error: Email address is not valid');
  await expect(preview.getByRole('row').nth(3)).toContainText('Error: Duplicate roll number (also on line 2)');
  await expect(page.getByRole('button', { name: 'Import 3 students' })).toBeDisabled();
  await expect(page.getByTestId('roster-totals')).toContainText('With errors: 2');

  // A file that is not a roster at all is refused with the server's message.
  await page.locator('#roster-file').setInputFiles({ name: 'notes.csv', mimeType: 'text/csv', buffer: Buffer.from('first,second\n1,2\n') });
  await expect(page.getByRole('alert').filter({ hasText: 'missing required columns' })).toBeVisible();

  // ----- a valid file is previewed, then imported -----
  const good = [
    'roll_number,name,email,group,extra_time_minutes',
    'E2E001,Asha Rao,e2e001@college.edu,A,',
    'E2E002,Bilal Khan,e2e002@college.edu,A,10',
    'E2E003,=HYPERLINK("http://example.invalid"),e2e003@college.edu,B,',
  ].join('\n');
  await page.locator('#roster-file').setInputFiles({ name: 'roster.csv', mimeType: 'text/csv', buffer: Buffer.from(good) });
  await expect(page.getByText(/The file is valid/)).toBeVisible();
  await expect(page.getByTestId('roster-totals')).toContainText('Groups: A, B');
  await page.getByRole('button', { name: 'Import 3 students' }).click();
  await expect(page.getByText('Roster imported: 3 added, 0 updated.')).toBeVisible();
  const roster = page.getByRole('table', { name: 'Students registered for this examination' });
  await expect(roster.getByRole('row')).toHaveCount(4);
  await expect(roster.getByRole('row', { name: /E2E002/ })).toContainText('10 min');
  await expect(roster.getByRole('row', { name: /E2E002/ })).toContainText('Not issued');

  // ----- credentials are shown once and can be saved as CSV -----
  await page.getByRole('button', { name: 'Issue missing credentials' }).click();
  const confirmIssue = page.getByRole('dialog', { name: 'Issue credentials to students without one?' });
  await expect(confirmIssue).toContainText('Credentials are shown once');
  await confirmIssue.getByRole('button', { name: 'Issue', exact: true }).click();
  const issued = page.getByRole('dialog', { name: '3 credentials issued' });
  await expect(issued.getByRole('alert')).toContainText('These credentials cannot be shown again');
  const shown = await issued.getByRole('table', { name: 'Issued credentials' }).getByRole('row', { name: /E2E001/ }).getByRole('cell').nth(3).textContent();
  expect(shown).toMatch(/^[A-Z0-9]{4}(-[A-Z0-9]{4}){2}$/);
  const [download] = await Promise.all([page.waitForEvent('download'), issued.getByRole('button', { name: 'Download as CSV' }).click()]);
  expect(download.suggestedFilename()).toMatch(/^E2E-quiz-credentials-\d{8}-\d{4}\.csv$/);
  const csv = await readFile(await download.path(), 'utf-8');
  expect(csv.charCodeAt(0)).toBe(0xfeff); // byte order mark, so spreadsheets read UTF-8
  const lines = csv.slice(1).trimEnd().split(/\r\n/);
  expect(lines[0]).toBe('roll_number,name,email,credential');
  expect(lines).toHaveLength(4);
  expect(lines[1]).toBe(`E2E001,Asha Rao,e2e001@college.edu,${shown}`);
  // The name that looks like a formula was neutralised for spreadsheets.
  expect(lines[3]).toMatch(/^E2E003,"'=HYPERLINK\(""http:\/\/example\.invalid""\)",e2e003@college\.edu,/);
  await issued.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(roster.getByRole('row', { name: /E2E002/ })).toContainText('Issued');
  // Asking again issues nothing, and nothing can be shown again.
  await page.getByRole('button', { name: 'Issue missing credentials' }).click();
  await page.getByRole('dialog', { name: 'Issue credentials to students without one?' }).getByRole('button', { name: 'Issue', exact: true }).click();
  await expect(page.getByText('Every student already has a credential. Nothing was issued.')).toBeVisible();

  await page.getByRole('button', { name: 'Remove Bilal Khan from the roster' }).click();
  await page.getByRole('dialog', { name: 'Remove Bilal Khan from the roster?' }).getByRole('button', { name: 'Remove student' }).click();
  await expect(roster.getByRole('row')).toHaveCount(3);

  // ----- assignment preview for a chosen student -----
  await openTab(page, 'Questions');
  const assignment = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Assignment preview' }) });
  await assignment.getByLabel(/^Student/).selectOption({ label: 'E2E001 · Asha Rao (A)' });
  await expect(assignment.getByText('Forecast for this student.')).toBeVisible();
  await expect(assignment.getByRole('listitem')).toContainText(['Sum of two integers']);

  // ----- lifecycle: publish, then cancel with a reason -----
  await openTab(page, 'Setup');
  await page.getByRole('button', { name: 'Publish', exact: true }).click();
  await page.getByRole('dialog', { name: 'Publish this examination?' }).getByRole('button', { name: 'Publish examination' }).click();
  await expect(page.getByText('Published', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Cancel examination' }).click();
  const cancel = page.getByRole('dialog', { name: 'Cancel this examination?' });
  await cancel.getByRole('button', { name: 'Cancel examination' }).click();
  await expect(cancel.getByText('Reason for cancelling is required.')).toBeVisible();
  await cancel.getByLabel('Reason for cancelling').fill('Created by the end-to-end test');
  await cancel.getByRole('button', { name: 'Cancel examination' }).click();
  await expect(page.getByText('Cancelled', { exact: true })).toBeVisible();
  await expect(page.getByText('This examination is finished. No further steps are available.')).toBeVisible();

  expect(problems).toEqual([]);
});

test('administration: users, one-time password, courses, settings, system status, audit log', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'admin@college.edu');
  await page.getByRole('link', { name: 'Administration' }).click();
  await expect(page.getByRole('heading', { name: 'Administration', level: 1 })).toBeVisible();

  // ----- users -----
  const users = page.getByRole('table', { name: 'User accounts' });
  await expect(users.getByRole('row', { name: /Ivan Instructor/ })).toContainText('Instructor');
  await page.getByLabel('Role').selectOption('teaching_assistant');
  await expect(users.getByRole('row')).toHaveCount(3);
  await page.getByLabel('Role').selectOption('');

  await page.getByRole('button', { name: 'Create staff account' }).click();
  const create = page.getByRole('dialog', { name: 'Create staff account' });
  await create.getByRole('button', { name: 'Create account' }).click();
  await expect(create.getByText('Enter a valid email address.')).toBeVisible();
  await create.getByLabel('Email').fill(newAccount.email);
  await create.getByLabel('Full name').fill('E2E Invigilator');
  await expect(create.getByLabel('Invigilator')).toBeChecked();
  await create.getByRole('button', { name: 'Create account' }).click();
  const secret = page.getByRole('dialog', { name: 'Account created for E2E Invigilator' });
  await expect(secret.getByRole('alert')).toContainText('This password cannot be shown again');
  newAccount = { ...newAccount, password: (await secret.getByTestId('one-time-password').textContent()) ?? '' };
  expect(newAccount.password.length).toBeGreaterThanOrEqual(12);
  await secret.getByRole('button', { name: 'I have noted it' }).click();
  await expect(page.getByTestId('one-time-password')).toHaveCount(0);
  await expect(users.getByRole('row', { name: /E2E Invigilator/ })).toContainText('Must change password');

  // Edit roles, then deactivate and reactivate another account.
  await page.getByRole('button', { name: 'Edit Tomas Assistant' }).click();
  const edit = page.getByRole('dialog', { name: 'Edit Tomas Assistant' });
  await edit.getByLabel('Invigilator').check();
  await expect(edit.getByText('Changing roles signs the user out')).toBeVisible();
  await edit.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByText('Account updated.')).toBeVisible();
  await expect(users.getByRole('row', { name: /Tomas Assistant/ })).toContainText('Invigilator, Teaching assistant');
  await page.getByRole('button', { name: 'Deactivate Tomas Assistant' }).click();
  await page.getByRole('dialog', { name: 'Deactivate Tomas Assistant?' }).getByRole('button', { name: 'Deactivate account' }).click();
  await expect(users.getByRole('row', { name: /Tomas Assistant/ })).toContainText('Deactivated');
  await page.getByRole('button', { name: 'Reactivate Tomas Assistant' }).click();
  await page.getByRole('dialog', { name: 'Reactivate Tomas Assistant?' }).getByRole('button', { name: 'Reactivate account' }).click();
  await expect(users.getByRole('row', { name: /Tomas Assistant/ })).toContainText('Active');
  // An administrator cannot deactivate their own account from here.
  await expect(page.getByRole('button', { name: 'Deactivate Ada Admin' })).toHaveCount(0);

  // Reset a password: a new one-time password is shown once.
  await page.getByRole('button', { name: 'Reset the password of Tomas Assistant' }).click();
  await page.getByRole('dialog', { name: 'Reset the password of Tomas Assistant?' }).getByRole('button', { name: 'Reset password' }).click();
  const reset = page.getByRole('dialog', { name: 'Password reset for Tomas Assistant' });
  await expect(reset.getByTestId('one-time-password')).toHaveText(/\S{12,}/);
  await reset.getByRole('button', { name: 'I have noted it' }).click();

  // ----- courses -----
  await page.getByRole('link', { name: 'Courses' }).click();
  await page.getByRole('button', { name: 'Create course' }).click();
  const course = page.getByRole('dialog', { name: 'Create course' });
  await course.getByLabel('Course code').fill('e2e101');
  await course.getByLabel('Name').fill('End-to-end testing');
  await course.getByRole('button', { name: 'Create course' }).click();
  await expect(page.getByText('Course E2E101 created.')).toBeVisible();
  const courses = page.getByRole('table', { name: 'Courses' });
  await expect(courses.getByRole('row', { name: /E2E101/ })).toContainText('None assigned');
  await page.getByRole('button', { name: 'Assign an instructor to E2E101' }).click();
  const assign = page.getByRole('dialog', { name: 'Assign an instructor to E2E101' });
  await assign.getByLabel('Instructor').selectOption({ label: 'Ivan Instructor · instructor@college.edu' });
  await assign.getByRole('button', { name: 'Assign instructor' }).click();
  await expect(courses.getByRole('row', { name: /E2E101/ })).toContainText('Ivan Instructor');
  await page.getByRole('button', { name: 'Remove Ivan Instructor from E2E101' }).click();
  await page.getByRole('dialog', { name: 'Remove Ivan Instructor from E2E101?' }).getByRole('button', { name: 'Remove instructor' }).click();
  await expect(courses.getByRole('row', { name: /E2E101/ })).toContainText('None assigned');

  // ----- institution settings -----
  await page.getByRole('link', { name: 'Institution settings' }).click();
  const support = page.getByRole('listitem').filter({ has: page.getByLabel(/^Support contact/) });
  await support.getByLabel(/^Support contact/).fill('Raise your hand, or call the examinations office on extension 4242.');
  await support.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('Support contact saved.')).toBeVisible();
  await expect(support).toContainText('Set here');
  const retention = page.getByRole('listitem').filter({ has: page.getByLabel(/^Submission retention days/) });
  await retention.getByLabel(/^Submission retention days/).fill('0');
  await expect(retention.getByText('Enter a number of days from 1 to 3650.')).toBeVisible();
  await expect(retention.getByRole('button', { name: 'Save' })).toBeDisabled();

  // ----- system status -----
  await page.getByRole('link', { name: 'System status' }).click();
  await expect(page.getByRole('heading', { name: 'Readiness' })).toBeVisible();
  await expect(page.getByText('Ready', { exact: true })).toBeVisible();
  await expect(page.getByText('No execution worker is connected')).toBeVisible();
  await expect(page.getByText(/Jobs waiting:/)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Configuration' })).toBeVisible();

  // ----- audit log -----
  await page.getByRole('link', { name: 'Audit log' }).click();
  const audit = page.getByRole('table', { name: 'System audit log' });
  await expect(audit).toContainText('settings.update');
  await page.getByLabel('Action starts with').fill('user.');
  await page.getByRole('button', { name: 'Apply filters' }).click();
  await expect(audit).toContainText('user.password_reset');
  await expect(audit).toContainText('user.create');
  await expect(audit).not.toContainText('settings.update');

  expect(problems).toEqual([]);
});

test('a new account must change its one-time password before anything else', async ({ page }) => {
  const problems = watchForProblems(page);
  expect(newAccount.password).not.toBe('');
  await signIn(page, newAccount.email, newAccount.password);
  await expect(page.getByRole('heading', { name: 'Choose a new password' })).toBeVisible();
  // No other page is reachable until the password is changed.
  await page.goto('/exams');
  await expect(page.getByRole('heading', { name: 'Choose a new password' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Examinations' })).toHaveCount(0);

  await page.getByLabel('One-time password').fill(newAccount.password);
  await page.getByLabel(/^New password/).fill('short');
  await page.getByLabel('Repeat new password').fill('short');
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(page.getByRole('alert')).toContainText('at least 12 characters');
  await page.getByLabel(/^New password/).fill('E2e-Strong-Passphrase-2026!');
  await page.getByLabel('Repeat new password').fill('E2e-Strong-Passphrase-2026');
  await expect(page.getByText('The two passwords do not match.')).toBeVisible();
  await page.getByLabel('Repeat new password').fill('E2e-Strong-Passphrase-2026!');
  await page.getByRole('button', { name: 'Change password' }).click();

  await expect(page.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible();
  await expect(page.getByText('You have not been assigned to an examination.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Create examination' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Administration' })).toHaveCount(0);

  // The old one-time password no longer works.
  await page.getByRole('button', { name: 'Sign out' }).click();
  await signIn(page, newAccount.email, newAccount.password);
  await expect(page.getByRole('alert')).toContainText('Incorrect email or password');

  expect(problems).toEqual([]);
});

test('an invigilator sees the live tabs and only the actions they were granted', async ({ page }) => {
  const problems = watchForProblems(page);
  await signInToExaminations(page, 'invigilator1@college.edu');
  await openExam(page);
  // An invigilator lands on the monitor.
  await expect(page).toHaveURL(/\/monitor$/);
  await expect(tabs(page).getByRole('link')).toHaveText(['Setup', 'Roster', 'Policy', 'Monitor', 'Incidents', 'Extensions and exceptions']);
  await expect(page.getByTestId('connection-state')).toContainText('Live');
  await expect(page.getByTestId('counter-submitted')).toContainText('1');
  await expect(page.getByTestId('counter-auto_finalized')).toContainText('1');

  // The policy is visible but cannot be changed.
  await openTab(page, 'Policy');
  await expect(page.getByText('Read only')).toBeVisible();
  await expect(page.getByLabel('Warnings before suspension')).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Save policy' })).toHaveCount(0);

  // Setup shows the access code and nothing that changes the examination.
  await openTab(page, 'Setup');
  await expect(page.getByTestId('access-code')).toHaveText('DEMO26');
  await expect(page.getByRole('button', { name: 'End', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Regenerate' })).toHaveCount(0);

  // Extensions are listed, but only those who manage the examination can grant them.
  await openTab(page, 'Extensions and exceptions');
  await expect(page.getByRole('table', { name: 'Additional-time allowances' })).toContainText('CS020');
  await expect(page.getByRole('button', { name: 'Grant additional time' })).toHaveCount(0);

  // On a submitted session the invigilator may look at the code and nothing else: reinstating is the instructor's.
  await openTab(page, 'Monitor');
  await monitorTable(page).getByRole('link', { name: 'CS001' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'CS001 · Demo Student 01' })).toBeVisible();
  await expect(page.getByText('No actions are available to you for a session in this state.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reinstate' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Recovery submission' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'View code', exact: true })).toBeVisible();

  expect(problems).toEqual([]);
});
