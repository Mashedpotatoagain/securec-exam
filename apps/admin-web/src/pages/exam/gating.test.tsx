/**
 * Capability gating as the user meets it: which tabs and which controls are
 * rendered for each role's capability list.
 */
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../components/Toast';
import { CAPABILITIES } from '../../lib/capabilities';
import type { ExamDetail } from '../../types/api';

const backend = vi.hoisted(() => ({
  getExam: vi.fn(),
  publishExam: vi.fn(),
  startExam: vi.fn(),
  pauseExam: vi.fn(),
  resumeExam: vi.fn(),
  endExam: vi.fn(),
  cancelExam: vi.fn(),
  regenerateAccessCode: vi.fn(),
  updateExam: vi.fn(),
}));

vi.mock('../../services/api', () => ({ backend }));

// Imported after the mock so the pages pick up the fake backend.
const { ExamIndex, ExamLayout } = await import('./ExamLayout');
const { SetupTab } = await import('./SetupTab');

const INSTRUCTOR = [...CAPABILITIES];
const INVIGILATOR = ['MONITOR', 'VIEW_CODE', 'REVIEW_INCIDENTS', 'ANNOUNCE', 'SUSPEND'];
const TEACHING_ASSISTANT = ['VIEW_SUBMISSIONS', 'EVALUATE', 'EXPORT_SUBMISSIONS', 'VIEW_QUESTIONS'];

function exam(capabilities: string[], overrides: Partial<ExamDetail> = {}): ExamDetail {
  const seesCode = capabilities.includes('MANAGE_EXAM') || capabilities.includes('MONITOR');
  return {
    id: 'e1',
    name: 'Practice Examination',
    course: { id: 'c1', code: 'CS101', name: 'Programming in C' },
    semester: 'Spring',
    status: 'PUBLISHED',
    scheduled_start: null,
    scheduled_end: null,
    duration_minutes: 90,
    actual_start_at: null,
    actual_end_at: null,
    paused_at: null,
    total_paused_seconds: 0,
    max_marks: 50,
    compiler_standard: 'c17',
    question_mode: 'COMMON',
    shuffle_questions: false,
    pool_draw_count: null,
    is_mock: true,
    late_entry_minutes: null,
    min_client_version: null,
    created_at: '2026-03-01T08:00:00Z',
    capabilities,
    assigned_group_id: null,
    ...(seesCode ? { access_code: 'DEMO26', access_code_expires_at: null } : {}),
    question_count: 5,
    candidate_count: 20,
    ...overrides,
  };
}

function open(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ToastProvider>
        <Routes>
          <Route path="/exams/:examId" element={<ExamLayout />}>
            <Route index element={<ExamIndex />} />
            <Route path="setup" element={<SetupTab />} />
            <Route path="monitor" element={<p>Monitor content</p>} />
            <Route path="incidents" element={<p>Incidents content</p>} />
            <Route path="submissions" element={<p>Submissions content</p>} />
          </Route>
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

async function tabNames(): Promise<string[]> {
  const nav = await screen.findByRole('navigation', { name: 'Examination sections' });
  return within(nav)
    .getAllByRole('link')
    .map((link) => link.textContent ?? '');
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('tabs', () => {
  it('shows a teaching assistant neither Monitor nor Incidents', async () => {
    backend.getExam.mockResolvedValue(exam(TEACHING_ASSISTANT));
    open('/exams/e1');
    expect(await tabNames()).toEqual(['Questions', 'Roster', 'Submissions']);
    expect(screen.queryByRole('link', { name: 'Monitor' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Incidents' })).toBeNull();
    // Opening the examination lands on the tab that fits the role.
    expect(await screen.findByText('Submissions content')).toBeTruthy();
  });

  it('refuses a hidden tab even when its address is typed in', async () => {
    backend.getExam.mockResolvedValue(exam(TEACHING_ASSISTANT));
    open('/exams/e1/monitor');
    expect(await screen.findByText(/You do not have access to this section/)).toBeTruthy();
    expect(screen.queryByText('Monitor content')).toBeNull();
  });

  it('lands an invigilator on the monitor and hides management tabs', async () => {
    backend.getExam.mockResolvedValue(exam(INVIGILATOR));
    open('/exams/e1');
    expect(await tabNames()).toEqual(['Setup', 'Roster', 'Policy', 'Monitor', 'Incidents', 'Extensions and exceptions']);
    expect(await screen.findByText('Monitor content')).toBeTruthy();
  });

  it('shows every tab to the instructor', async () => {
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR));
    open('/exams/e1');
    expect(await tabNames()).toHaveLength(11);
  });
});

describe('setup tab controls', () => {
  it('offers lifecycle steps, editing and a new access code to the instructor', async () => {
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR));
    open('/exams/e1/setup');
    expect(await screen.findByRole('button', { name: 'Start' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Cancel examination' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Edit details' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Regenerate' })).toBeTruthy();
    expect(screen.getByTestId('access-code').textContent).toBe('DEMO26');
    // Steps that do not apply to a published examination are not offered.
    expect(screen.queryByRole('button', { name: 'Publish' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Pause' })).toBeNull();
  });

  it('shows an invigilator the access code but no way to change the examination', async () => {
    backend.getExam.mockResolvedValue(exam(INVIGILATOR));
    open('/exams/e1/setup');
    expect((await screen.findByTestId('access-code')).textContent).toBe('DEMO26');
    for (const name of ['Start', 'Publish', 'Pause', 'End', 'Cancel examination', 'Edit details', 'Regenerate']) {
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
    expect(screen.queryByRole('heading', { name: 'Lifecycle' })).toBeNull();
  });

  it('offers no lifecycle steps once the examination has ended', async () => {
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR, { status: 'ENDED' }));
    open('/exams/e1/setup');
    expect(await screen.findByText(/This examination is finished/)).toBeTruthy();
    for (const name of ['Start', 'End', 'Cancel examination', 'Edit details', 'Regenerate']) {
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
  });
});

describe('confirmation dialogs', () => {
  it('starts the examination only after confirmation', async () => {
    const user = userEvent.setup();
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR));
    backend.startExam.mockResolvedValue({ ...exam(INSTRUCTOR, { status: 'ACTIVE' }), admitted: 0 });
    open('/exams/e1/setup');

    await user.click(await screen.findByRole('button', { name: 'Start' }));
    const dialog = await screen.findByRole('dialog', { name: 'Start the examination now?' });
    expect(backend.startExam).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole('button', { name: 'Start examination' }));
    await waitFor(() => expect(backend.startExam).toHaveBeenCalledWith('e1'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    // The examination is fetched again so the new status shows.
    expect(backend.getExam.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it('does not start when the dialog is cancelled', async () => {
    const user = userEvent.setup();
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR));
    open('/exams/e1/setup');
    await user.click(await screen.findByRole('button', { name: 'Start' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(backend.startExam).not.toHaveBeenCalled();
  });

  it('requires a reason before cancelling an examination', async () => {
    const user = userEvent.setup();
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR));
    backend.cancelExam.mockResolvedValue({ ...exam(INSTRUCTOR, { status: 'CANCELLED' }), settled: {} });
    open('/exams/e1/setup');

    await user.click(await screen.findByRole('button', { name: 'Cancel examination' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cancel this examination?' });
    const confirm = within(dialog).getByRole('button', { name: 'Cancel examination' });

    await user.click(confirm);
    expect(backend.cancelExam).not.toHaveBeenCalled();
    expect(within(dialog).getByText(/Reason for cancelling is required/)).toBeTruthy();

    const reason = within(dialog).getByRole('textbox', { name: /Reason for cancelling/ });
    await user.type(reason, 'no');
    await user.click(confirm);
    expect(backend.cancelExam).not.toHaveBeenCalled();
    expect(within(dialog).getByText(/Enter at least 3 characters/)).toBeTruthy();

    await user.clear(reason);
    await user.type(reason, '  Fire alarm in the hall  ');
    await user.click(confirm);
    await waitFor(() => expect(backend.cancelExam).toHaveBeenCalledWith('e1', 'Fire alarm in the hall'));
  });

  it('keeps the dialog open and shows the server message when the action is refused', async () => {
    const user = userEvent.setup();
    const { ApiError } = await import('../../services/apiClient');
    backend.getExam.mockResolvedValue(exam(INSTRUCTOR, { status: 'DRAFT', question_count: 0 }));
    backend.publishExam.mockRejectedValue(new ApiError(409, 'NO_QUESTIONS', 'Add at least one question before publishing', null, 'req-9'));
    open('/exams/e1/setup');

    await user.click(await screen.findByRole('button', { name: 'Publish' }));
    const dialog = await screen.findByRole('dialog', { name: 'Publish this examination?' });
    await user.click(within(dialog).getByRole('button', { name: 'Publish examination' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert.textContent).toContain('Add at least one question before publishing');
    expect(alert.textContent).toContain('req-9');
    expect(screen.getByRole('dialog')).toBeTruthy();
  });
});
