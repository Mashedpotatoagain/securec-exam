/**
 * Advisory categories on the Policy tab: the server accepts only "Record only"
 * for them, so the form offers nothing else and never sends anything else.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../components/Toast';
import { CAPABILITIES } from '../../lib/capabilities';
import type { ExamDetail, Policy, PolicyBundle } from '../../types/api';

const backend = vi.hoisted(() => ({
  getExam: vi.fn(),
  getPolicy: vi.fn(),
  updatePolicy: vi.fn(),
}));

vi.mock('../../services/api', () => ({ backend }));

// Imported after the mock so the pages pick up the fake backend.
const { ExamLayout } = await import('./ExamLayout');
const { PolicyTab } = await import('./PolicyTab');

const EXAM: ExamDetail = {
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
  capabilities: [...CAPABILITIES],
  assigned_group_id: null,
  access_code: 'DEMO26',
  access_code_expires_at: null,
  question_count: 5,
  candidate_count: 20,
};

const POLICY: Policy = {
  preset: 'CUSTOM',
  // An older policy could hold an enforcing action for an advisory category.
  enforcement: { EXAM_FOCUS_LOST: 'WARN_CONTINUE', UNUSUAL_CODE_INSERTION: 'WARN_CONTINUE' },
  warn_limit: 2,
  autosave_local_ms: 2000,
  autosave_sync_ms: 5000,
  heartbeat_interval_s: 5,
  heartbeat_warning_s: 15,
  heartbeat_disconnect_s: 30,
  connectivity_mode: 'STRICT',
  offline_grace_seconds: 120,
  allow_internal_clipboard: true,
  allow_code_completion: false,
  allow_question_submit: true,
  allow_self_resume_same_device: true,
  record_foreground_process: false,
  content_protection: true,
  max_displays: 1,
  focus_confirm_ms: 5000,
  large_insert_threshold: 400,
  compile_rate_per_minute: 12,
  mandatory_checks: ['app_version', 'kiosk_mode'],
  verified_checks: ['app_version'],
  prohibited_categories: ['remote_access'],
  limits: { cpu_time_ms: 2000 },
  accessibility: {},
  submission_retention_days: null,
  incident_retention_days: null,
};

const BUNDLE: PolicyBundle = {
  policy: POLICY,
  configurable_categories: ['EXAM_FOCUS_LOST', 'UNUSUAL_CODE_INSERTION'],
  presets: { STANDARD: { EXAM_FOCUS_LOST: 'WARN_CONTINUE', UNUSUAL_CODE_INSERTION: 'MONITOR_ONLY' } },
  default_limits: { cpu_time_ms: 2000 },
  limit_ceilings: { cpu_time_ms: 10000 },
  client_checks: ['kiosk_mode'],
  server_checks: ['app_version'],
};

function open() {
  return render(
    <MemoryRouter initialEntries={['/exams/e1/policy']}>
      <ToastProvider>
        <Routes>
          <Route path="/exams/:examId" element={<ExamLayout />}>
            <Route path="policy" element={<PolicyTab />} />
          </Route>
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

function optionLabels(select: HTMLElement): string[] {
  return [...(select as HTMLSelectElement).options].map((option) => option.textContent ?? '');
}

beforeEach(() => {
  vi.clearAllMocks();
  backend.getExam.mockResolvedValue(EXAM);
  backend.getPolicy.mockResolvedValue(BUNDLE);
  backend.updatePolicy.mockImplementation(async (_examId: string, changes: Partial<Policy>) => ({ ...POLICY, ...changes }));
});

describe('advisory categories', () => {
  it('offers only "Record only" and says why', async () => {
    open();
    const advisory = (await screen.findByLabelText('Unusual code insertion')) as HTMLSelectElement;
    expect(optionLabels(advisory)).toEqual(['Record only']);
    expect(advisory.value).toBe('MONITOR_ONLY');
    const hint = document.getElementById(advisory.getAttribute('aria-describedby') ?? '');
    expect(hint?.textContent).toBe('Advisory: recorded for reviewers, never enforced.');
  });

  it('still offers every action for a category the server enforces', async () => {
    open();
    const enforceable = (await screen.findByLabelText('Exam focus lost')) as HTMLSelectElement;
    expect(optionLabels(enforceable)).toEqual(['Record only', 'Warn and continue', 'Warn, then suspend', 'Suspend for review', 'Finalise automatically']);
    expect(enforceable.value).toBe('WARN_CONTINUE');
    expect(enforceable.getAttribute('aria-describedby')).toBeNull();
  });

  it('sends "Record only" for an advisory category even when the stored policy said otherwise', async () => {
    const user = userEvent.setup();
    open();
    await user.selectOptions(await screen.findByLabelText('Exam focus lost'), 'SUSPEND_PENDING_REVIEW');
    await user.click(screen.getByRole('button', { name: 'Save policy' }));
    await waitFor(() => expect(backend.updatePolicy).toHaveBeenCalledTimes(1));
    const [examId, changes] = backend.updatePolicy.mock.calls[0] as [string, Partial<Policy>];
    expect(examId).toBe('e1');
    expect(changes.enforcement).toEqual({ EXAM_FOCUS_LOST: 'SUSPEND_PENDING_REVIEW', UNUSUAL_CODE_INSERTION: 'MONITOR_ONLY' });
  });
});
