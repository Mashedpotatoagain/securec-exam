import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { RosterPreview as RosterPreviewData, RosterPreviewRow } from '../types/api';
import { RosterPreview } from './RosterPreview';

function row(overrides: Partial<RosterPreviewRow> & { line: number }): RosterPreviewRow {
  return {
    roll_number: `CS00${overrides.line}`,
    name: `Student ${overrides.line}`,
    email: `cs00${overrides.line}@college.edu`,
    group: 'A',
    section: '1',
    department: '',
    semester: '',
    registration_number: '',
    extra_time_minutes: 0,
    action: 'create',
    errors: [],
    warnings: [],
    ...overrides,
  };
}

const INVALID: RosterPreviewData = {
  rows: [
    row({ line: 2 }),
    row({ line: 3, email: 'not-an-email', errors: ['Email address is not valid'] }),
    row({ line: 4, roll_number: 'CS002', errors: ['Duplicate roll number (also on line 2)', 'Name is missing'], name: '' }),
    row({ line: 5, action: 'already_enrolled', warnings: ["Already on this examination's roster; details will be updated"] }),
  ],
  total: 4,
  valid: 2,
  invalid: 2,
  groups: ['A'],
  can_import: false,
};

const VALID: RosterPreviewData = {
  rows: [row({ line: 2 }), row({ line: 3, extra_time_minutes: 15 }), row({ line: 4, group: 'B' })],
  total: 3,
  valid: 3,
  invalid: 0,
  groups: ['A', 'B'],
  can_import: true,
};

function importButton(): HTMLButtonElement {
  return screen.getByRole('button', { name: /^Import \d+ students?$/ }) as HTMLButtonElement;
}

describe('RosterPreview', () => {
  it('shows every row with its line number', () => {
    render(<RosterPreview preview={INVALID} fileName="roster.csv" onImport={vi.fn()} onDiscard={vi.fn()} />);
    const table = screen.getByRole('table', { name: 'Roster file preview' });
    // One header row and one row for each line of the file.
    expect(within(table).getAllByRole('row')).toHaveLength(1 + INVALID.rows.length);
    for (const line of ['2', '3', '4', '5']) expect(within(table).getByRole('cell', { name: line })).toBeTruthy();
  });

  it('shows each error and warning on the row it belongs to', () => {
    render(<RosterPreview preview={INVALID} fileName="roster.csv" onImport={vi.fn()} onDiscard={vi.fn()} />);
    const table = screen.getByRole('table', { name: 'Roster file preview' });
    const rows = within(table).getAllByRole('row');

    const third = rows[2]!;
    expect(within(third).getByText('Error: Email address is not valid')).toBeTruthy();
    expect(within(third).getByText('Error')).toBeTruthy();

    const fourth = rows[3]!;
    expect(within(fourth).getByText('Error: Duplicate roll number (also on line 2)')).toBeTruthy();
    expect(within(fourth).getByText('Error: Name is missing')).toBeTruthy();

    const fifth = rows[4]!;
    expect(within(fifth).getByText("Warning: Already on this examination's roster; details will be updated")).toBeTruthy();
    expect(within(fifth).getByText('Already on roster')).toBeTruthy();

    // A clean row says so in words, not only by lacking colour.
    expect(within(rows[1]!).getByText('Valid')).toBeTruthy();
    expect(within(rows[1]!).getByText('None')).toBeTruthy();
  });

  it('shows the totals the server reported', () => {
    render(<RosterPreview preview={INVALID} fileName="roster.csv" onImport={vi.fn()} onDiscard={vi.fn()} />);
    const totals = screen.getByTestId('roster-totals');
    expect(totals.textContent).toContain('File: roster.csv');
    expect(totals.textContent).toContain('Rows: 4');
    expect(totals.textContent).toContain('Valid: 2');
    expect(totals.textContent).toContain('With errors: 2');
    expect(totals.textContent).toContain('With warnings: 1');
    expect(totals.textContent).toContain('Groups: A');
  });

  it('disables import and explains why when the server says the file cannot be imported', async () => {
    const onImport = vi.fn();
    render(<RosterPreview preview={INVALID} fileName="roster.csv" onImport={onImport} onDiscard={vi.fn()} />);
    expect(importButton().disabled).toBe(true);
    await userEvent.click(importButton());
    expect(onImport).not.toHaveBeenCalled();
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('The file cannot be imported');
    expect(alert.textContent).toContain('2 rows have errors');
  });

  it('keeps import disabled when can_import is false even if no row lists an error', () => {
    const preview: RosterPreviewData = { rows: [], total: 0, valid: 0, invalid: 0, groups: [], can_import: false };
    render(<RosterPreview preview={preview} fileName="empty.csv" onImport={vi.fn()} onDiscard={vi.fn()} />);
    expect(importButton().disabled).toBe(true);
    expect(screen.getByRole('alert').textContent).toContain('It contains no students');
  });

  it('enables import for a valid file and calls back once', async () => {
    const onImport = vi.fn();
    render(<RosterPreview preview={VALID} fileName="roster.xlsx" onImport={onImport} onDiscard={vi.fn()} />);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByText(/The file is valid/)).toBeTruthy();
    expect(importButton().disabled).toBe(false);
    expect(importButton().textContent).toBe('Import 3 students');
    await userEvent.click(importButton());
    expect(onImport).toHaveBeenCalledTimes(1);
  });

  it('blocks a second import while one is running', () => {
    render(<RosterPreview preview={VALID} fileName="roster.csv" onImport={vi.fn()} onDiscard={vi.fn()} importing />);
    const busy = screen.getByRole('button', { name: 'Importing…' }) as HTMLButtonElement;
    expect(busy.disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Discard' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('can narrow the table to rows with problems', async () => {
    render(<RosterPreview preview={INVALID} fileName="roster.csv" onImport={vi.fn()} onDiscard={vi.fn()} />);
    await userEvent.click(screen.getByRole('checkbox', { name: 'Show only rows with errors or warnings' }));
    const table = screen.getByRole('table', { name: 'Roster file preview' });
    expect(within(table).getAllByRole('row')).toHaveLength(1 + 3);
  });

  it('renders hostile cell content as text', () => {
    const preview: RosterPreviewData = {
      ...VALID,
      rows: [row({ line: 2, name: '<img src=x onerror=alert(1)>' })],
      total: 1,
      valid: 1,
    };
    const { container } = render(<RosterPreview preview={preview} fileName="roster.csv" onImport={vi.fn()} onDiscard={vi.fn()} />);
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeTruthy();
  });

  it('calls back when discarded', async () => {
    const onDiscard = vi.fn();
    render(<RosterPreview preview={VALID} fileName="roster.csv" onImport={vi.fn()} onDiscard={onDiscard} />);
    await userEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(onDiscard).toHaveBeenCalledTimes(1);
  });
});
