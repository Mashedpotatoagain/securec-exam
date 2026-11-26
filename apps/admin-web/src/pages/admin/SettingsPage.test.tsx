/**
 * Institution settings and the manual retention run: what the page says the
 * settings do, and that data is deleted only after an explicit confirmation.
 */
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../components/Toast';

const backend = vi.hoisted(() => ({
  listSettings: vi.fn(),
  listExams: vi.fn(),
  updateSetting: vi.fn(),
  runRetention: vi.fn(),
}));

vi.mock('../../services/api', () => ({ backend }));

// Imported after the mock so the page picks up the fake backend.
const { SettingsPage } = await import('./SettingsPage');

const SETTINGS = [
  { key: 'institution_name', value: 'Example College', description: 'Name shown in the student application and on receipts', overridden: true },
  { key: 'privacy_notice_url', value: '', description: "Link to the institution's approved examination privacy notice", overridden: false },
  { key: 'submission_retention_days', value: 365, description: 'Days to keep submissions after an examination ends', overridden: false },
];

function open() {
  return render(
    <ToastProvider>
      <SettingsPage />
    </ToastProvider>,
  );
}

async function confirmRun(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'Run retention now' }));
  const dialog = await screen.findByRole('dialog', { name: 'Apply the retention periods now?' });
  return dialog;
}

beforeEach(() => {
  vi.clearAllMocks();
  backend.listSettings.mockResolvedValue(SETTINGS);
  backend.listExams.mockResolvedValue([{ id: 'e1', name: 'Midterm', course: { id: 'c1', code: 'CS101', name: 'Programming in C' } }]);
});

describe('institution settings', () => {
  it('says where each setting is used', async () => {
    open();
    expect(await screen.findByLabelText(/^Privacy notice URL/)).toBeTruthy();
    expect(screen.getByText(/are sent to the student application together with its sign-in configuration/)).toBeTruthy();
    expect(screen.getByText(/does not set its own value on its Policy tab; when neither is set, the server default applies/)).toBeTruthy();
    // The order the retention job uses is stated next to the button that runs it.
    expect(screen.getByText(/the examination's own policy value, then the setting above, then the server default/)).toBeTruthy();
    expect(screen.getByText(/Audit entries are never deleted/)).toBeTruthy();
  });

  it('accepts only an https address for the privacy notice, as the server does', async () => {
    const user = userEvent.setup();
    open();
    const field = await screen.findByLabelText(/^Privacy notice URL/);
    const item = field.closest('li')!;
    await user.type(field, 'http://college.example/privacy');
    expect(within(item).getByText('Enter an address that starts with https://, or leave it empty.')).toBeTruthy();
    expect((within(item).getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    await user.clear(field);
    await user.type(field, 'https://college.example/privacy');
    expect(within(item).queryByText(/starts with https/)).toBeNull();
    backend.updateSetting.mockResolvedValue({ key: 'privacy_notice_url', value: 'https://college.example/privacy' });
    await user.click(within(item).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(backend.updateSetting).toHaveBeenCalledWith('privacy_notice_url', 'https://college.example/privacy'));
  });
});

describe('running retention by hand', () => {
  it('deletes nothing until the confirmation is given', async () => {
    const user = userEvent.setup();
    open();
    await screen.findByLabelText(/^Institution name/);
    const dialog = await confirmRun(user);
    expect(backend.runRetention).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(backend.runRetention).not.toHaveBeenCalled();
    expect(screen.queryByTestId('retention-report')).toBeNull();
  });

  it('shows what was removed, by examination, leaving out counts of zero', async () => {
    backend.runRetention.mockResolvedValue({
      examinations: [
        { exam_id: 'e1', incident_data: { security_events: 12, heartbeats: 0, assistance_requests: 2 } },
        { exam_id: 'unknown-exam', submission_data: { submissions: 3 } },
      ],
      defaults: { submission_retention_days: 365, incident_retention_days: 180 },
    });
    const user = userEvent.setup();
    open();
    await screen.findByLabelText(/^Institution name/);
    const dialog = await confirmRun(user);
    await user.click(within(dialog).getByRole('button', { name: 'Run retention now' }));
    await waitFor(() => expect(backend.runRetention).toHaveBeenCalledTimes(1));

    const table = await screen.findByRole('table', { name: 'Data removed by this retention run' });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain('CS101 Midterm');
    expect(rows[0]!.textContent).toContain('Security events: 12 · Assistance requests: 2');
    expect(rows[0]!.textContent).not.toContain('Heartbeats');
    expect(rows[0]!.textContent).toContain('Nothing removed'); // no submission data was due for this examination
    // An examination the list does not know is still reported, by its identifier.
    expect(rows[1]!.textContent).toContain('unknown-exam');
    expect(rows[1]!.textContent).toContain('Submissions: 3');
    expect(screen.getByTestId('retention-report').textContent).toContain('submissions 365 days, monitoring and incident data 180 days');
  });

  it('says so when nothing was due', async () => {
    backend.runRetention.mockResolvedValue({ examinations: [] });
    const user = userEvent.setup();
    open();
    await screen.findByLabelText(/^Institution name/);
    const dialog = await confirmRun(user);
    await user.click(within(dialog).getByRole('button', { name: 'Run retention now' }));
    // A notice puts its tone in words before the title, so match the title within it.
    expect(await screen.findByText(/Nothing was due for deletion$/)).toBeTruthy();
    expect(screen.queryByRole('table', { name: 'Data removed by this retention run' })).toBeNull();
  });

  it('keeps the dialog open and reports nothing when the server refuses', async () => {
    backend.runRetention.mockRejectedValue(new Error('The server could not run retention'));
    const user = userEvent.setup();
    open();
    await screen.findByLabelText(/^Institution name/);
    const dialog = await confirmRun(user);
    await user.click(within(dialog).getByRole('button', { name: 'Run retention now' }));
    await waitFor(() => expect(backend.runRetention).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole('dialog', { name: 'Apply the retention periods now?' })).toBeTruthy();
    expect(screen.queryByTestId('retention-report')).toBeNull();
  });
});
