import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../services/apiClient';
import { ConfirmDialog, reasonProblem, type ReasonRequirement } from './Dialog';

describe('reasonProblem', () => {
  const required: ReasonRequirement = { label: 'Reason', required: true, minLength: 3 };
  const optional: ReasonRequirement = { label: 'Reason', required: false };

  it('accepts anything when no reason is asked for', () => {
    expect(reasonProblem('', undefined)).toBeNull();
  });

  it('demands a required reason of the minimum length, ignoring surrounding spaces', () => {
    expect(reasonProblem('', required)).toBe('Reason is required.');
    expect(reasonProblem('   ', required)).toBe('Reason is required.');
    expect(reasonProblem(' ab ', required)).toBe('Enter at least 3 characters.');
    expect(reasonProblem('abc', required)).toBeNull();
  });

  it('lets an optional reason stay empty', () => {
    expect(reasonProblem('', optional)).toBeNull();
    expect(reasonProblem('because', optional)).toBeNull();
  });
});

function Harness({ onConfirm, reason }: { onConfirm: (reason: string) => Promise<void>; reason?: ReasonRequirement }) {
  const [open, setOpen] = useState(false);
  return (
    <main id="main" tabIndex={-1}>
      <button type="button" onClick={() => setOpen(true)}>
        Suspend student
      </button>
      <button type="button">Another control</button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Suspend this student?"
        description="Editing is blocked until staff resume the session."
        confirmLabel="Suspend session"
        variant="danger"
        reason={reason}
        onConfirm={onConfirm}
      />
    </main>
  );
}

const REASON: ReasonRequirement = { label: 'Reason', required: true, minLength: 3, hint: 'Shown to the student.' };

describe('ConfirmDialog', () => {
  it('is a labelled, described modal dialog', async () => {
    const user = userEvent.setup();
    render(<Harness onConfirm={vi.fn().mockResolvedValue(undefined)} reason={REASON} />);
    await user.click(screen.getByRole('button', { name: 'Suspend student' }));
    const dialog = await screen.findByRole('dialog', { name: 'Suspend this student?' });
    const description = document.getElementById(dialog.getAttribute('aria-describedby') ?? '');
    expect(description?.textContent).toBe('Editing is blocked until staff resume the session.');
    // The page behind is hidden from assistive technology while the dialog is open.
    expect(screen.queryByRole('button', { name: 'Another control' })).toBeNull();
  });

  it('moves focus into the dialog, keeps it there, and returns it to the opener on Escape', async () => {
    const user = userEvent.setup();
    render(<Harness onConfirm={vi.fn().mockResolvedValue(undefined)} reason={REASON} />);
    const opener = screen.getByRole('button', { name: 'Suspend student' });
    await user.click(opener);
    const dialog = await screen.findByRole('dialog');
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));

    // Tabbing many times never leaves the dialog.
    for (let step = 0; step < 8; step += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }

    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(opener));
  });

  it('does not confirm without the required reason and says why', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    render(<Harness onConfirm={onConfirm} reason={REASON} />);
    await user.click(screen.getByRole('button', { name: 'Suspend student' }));
    const dialog = await screen.findByRole('dialog');

    await user.click(within(dialog).getByRole('button', { name: 'Suspend session' }));
    expect(onConfirm).not.toHaveBeenCalled();
    const field = within(dialog).getByRole('textbox', { name: /Reason/ });
    expect(field.getAttribute('aria-invalid')).toBe('true');
    const errorId = (field.getAttribute('aria-describedby') ?? '').split(' ').find((id) => id.endsWith('-error')) ?? '';
    expect(document.getElementById(errorId)?.textContent).toContain('Reason is required.');
  });

  it('passes the trimmed reason and closes on success', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    render(<Harness onConfirm={onConfirm} reason={REASON} />);
    await user.click(screen.getByRole('button', { name: 'Suspend student' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByRole('textbox', { name: /Reason/ }), '  Phone seen on the desk ');
    await user.click(within(dialog).getByRole('button', { name: 'Suspend session' }));
    await waitFor(() => expect(onConfirm).toHaveBeenCalledWith('Phone seen on the desk'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('stays open and shows the error when the action fails', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn().mockRejectedValue(new ApiError(409, 'INVALID_TRANSITION', 'The session cannot be suspended from this state'));
    render(<Harness onConfirm={onConfirm} />);
    await user.click(screen.getByRole('button', { name: 'Suspend student' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Suspend session' }));
    expect((await within(dialog).findByRole('alert')).textContent).toContain('The session cannot be suspended from this state');
    expect(screen.getByRole('dialog')).toBeTruthy();
  });

  it('does not close on Escape while the action is running', async () => {
    const user = userEvent.setup();
    let finish: () => void = () => undefined;
    const onConfirm = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        }),
    );
    render(<Harness onConfirm={onConfirm} />);
    await user.click(screen.getByRole('button', { name: 'Suspend student' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Suspend session' }));
    await waitFor(() => expect(onConfirm).toHaveBeenCalledTimes(1));
    await user.keyboard('{Escape}');
    expect(screen.getByRole('dialog')).toBeTruthy();
    finish();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});
