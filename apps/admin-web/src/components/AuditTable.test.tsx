import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { AuditEntry } from '../types/api';
import { AuditTable } from './AuditTable';

const ACTOR_ID = '0b9d5c3e-6a1f-4f2b-9c7d-2e8a4b6c1d0f';

const ENTRIES: AuditEntry[] = [
  {
    id: 3,
    occurred_at: '2026-03-01T09:00:00Z',
    actor_id: ACTOR_ID,
    actor_name: 'Ivan Instructor',
    actor_email: 'instructor@college.edu',
    actor_roles: 'instructor',
    action: 'exam.start',
    object_type: 'examination',
    object_id: 'e1',
    exam_id: 'e1',
    ip_address: '10.0.0.5',
    details: {},
  },
  {
    id: 2,
    occurred_at: '2026-03-01T08:59:00Z',
    actor_id: null,
    actor_name: 'System',
    actor_email: '',
    actor_roles: 'system',
    action: 'retention.purge',
    object_type: 'examination',
    object_id: 'e0',
    exam_id: 'e0',
    ip_address: null,
    details: { exam_id: 'e0' },
  },
];

function byCell(caption: string, row: number): HTMLElement {
  const rows = within(screen.getByRole('table', { name: caption })).getAllByRole('row');
  return within(rows[row]!).getAllByRole('cell')[2]!;
}

describe('AuditTable', () => {
  it('shows who acted by name, role and email', () => {
    render(<AuditTable entries={ENTRIES} caption="Audit trail of this examination" />);
    const cell = byCell('Audit trail of this examination', 1);
    expect(cell.textContent).toContain('Ivan Instructor');
    expect(cell.textContent).toContain('Instructor');
    expect(cell.textContent).toContain('instructor@college.edu');
    // Without the option the identifier stays out of the way.
    expect(cell.textContent).not.toContain(ACTOR_ID);
  });

  it('also shows the user identifier that the system-wide filter takes, so it can be copied', () => {
    render(<AuditTable entries={ENTRIES} caption="System audit log" showExam showActorId />);
    const cell = byCell('System audit log', 1);
    expect(cell.textContent).toContain('instructor@college.edu');
    const identifier = within(cell).getByTitle('User identifier');
    expect(identifier.textContent).toBe(ACTOR_ID);
    expect(identifier.className).toContain('select-all');
  });

  it('shows entries written by the server as System, with no identifier', () => {
    render(<AuditTable entries={ENTRIES} caption="System audit log" showExam showActorId />);
    const cell = byCell('System audit log', 2);
    expect(cell.textContent).toContain('System');
    expect(within(cell).queryByTitle('User identifier')).toBeNull();
  });
});
