import * as RadixDialog from '@radix-ui/react-dialog';
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Button, type ButtonVariant } from './Button';
import { ErrorNotice } from './Feedback';
import { TextArea, TextField } from './Form';

const SIZES = {
  sm: 'max-w-md',
  md: 'max-w-xl',
  lg: 'max-w-3xl',
  xl: 'max-w-6xl',
} as const;

let openDialogs = 0;

/**
 * Stops the page behind a dialog from scrolling by toggling a class.
 *
 * Radix's own overlay does this by injecting a `<style>` element, which the
 * portal's Content Security Policy (no inline styles) would block. So the
 * overlay below is a plain element and the scroll lock lives in index.css.
 */
function useScrollLock(active: boolean): void {
  useEffect(() => {
    if (!active) return undefined;
    openDialogs += 1;
    document.documentElement.classList.add('dialog-open');
    return () => {
      openDialogs -= 1;
      if (openDialogs <= 0) {
        openDialogs = 0;
        document.documentElement.classList.remove('dialog-open');
      }
    };
  }, [active]);
}

export interface ModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  size?: keyof typeof SIZES;
  children?: ReactNode;
  /** Buttons at the bottom of the dialog. */
  footer?: ReactNode;
  /** Keep the dialog open while a request is running. */
  busy?: boolean;
}

/**
 * A modal dialog built on Radix: focus moves in when it opens, stays inside
 * while it is open, Escape closes it, and focus goes back to the control that
 * opened it. Clicking outside does not close it, so a half-typed reason is not
 * lost to a stray click.
 */
export function Modal({ open, onOpenChange, title, description, size = 'md', children, footer, busy = false }: ModalProps) {
  const opener = useRef<HTMLElement | null>(null);
  useScrollLock(open);

  return (
    <RadixDialog.Root open={open} onOpenChange={(next) => (busy && !next ? undefined : onOpenChange(next))}>
      <RadixDialog.Portal>
        <div className="fixed inset-0 z-40 bg-overlay" aria-hidden="true" />
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-3 sm:p-6">
          <RadixDialog.Content
            className={`pointer-events-auto my-auto w-full ${SIZES[size]} rounded-lg border border-line bg-surface text-ink shadow-xl`}
            {...(description ? {} : { 'aria-describedby': undefined })}
            onOpenAutoFocus={() => {
              // Still the control that opened the dialog at this point.
              opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
            }}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              const target = opener.current;
              if (target && target.isConnected && !target.hasAttribute('disabled')) target.focus();
              else document.getElementById('main')?.focus();
            }}
            onInteractOutside={(event) => event.preventDefault()}
          >
            <div className="flex items-start justify-between gap-4 border-b border-line px-4 py-3">
              <div className="min-w-0">
                <RadixDialog.Title className="text-base font-semibold text-ink">{title}</RadixDialog.Title>
                {description ? (
                  <RadixDialog.Description className="mt-1 text-sm text-ink-muted">{description}</RadixDialog.Description>
                ) : null}
              </div>
              <RadixDialog.Close asChild>
                <button
                  type="button"
                  className="-mr-1 rounded px-2 py-1 text-sm text-ink-muted hover:bg-raised hover:text-ink"
                  aria-label="Close dialog"
                  disabled={busy}
                >
                  <span aria-hidden="true">{'✕'}</span>
                </button>
              </RadixDialog.Close>
            </div>
            {children ? <div className="px-4 py-3">{children}</div> : null}
            {footer ? <div className="flex flex-wrap justify-end gap-2 border-t border-line px-4 py-3">{footer}</div> : null}
          </RadixDialog.Content>
        </div>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export interface ReasonRequirement {
  label: string;
  /** When false the field is shown but may be left empty. */
  required: boolean;
  minLength?: number;
  maxLength?: number;
  hint?: string;
  multiline?: boolean;
}

export interface ConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  confirmLabel: string;
  variant?: ButtonVariant;
  /** Ask for a reason. The confirm button stays disabled until a required reason is long enough. */
  reason?: ReasonRequirement;
  /** Rejecting keeps the dialog open and shows the error inside it. */
  onConfirm: (reason: string) => Promise<void>;
  children?: ReactNode;
}

/** Whether a typed reason satisfies the requirement. Exported for tests. */
export function reasonProblem(value: string, requirement: ReasonRequirement | undefined): string | null {
  if (!requirement) return null;
  const length = value.trim().length;
  const minimum = requirement.required ? Math.max(1, requirement.minLength ?? 1) : 0;
  if (requirement.required && length === 0) return `${requirement.label} is required.`;
  if (length > 0 && length < minimum) return `Enter at least ${minimum} characters.`;
  if (!requirement.required && length > 0 && requirement.minLength && length < requirement.minLength) {
    return `Enter at least ${requirement.minLength} characters, or leave it empty.`;
  }
  return null;
}

/** A confirmation step for an action that changes an examination or a student's session. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  variant = 'primary',
  reason,
  onConfirm,
  children,
}: ConfirmDialogProps) {
  const [value, setValue] = useState('');
  const [touched, setTouched] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const formId = useId();

  useEffect(() => {
    if (open) {
      setValue('');
      setTouched(false);
      setError(null);
      setPending(false);
    }
  }, [open]);

  const problem = reasonProblem(value, reason);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (problem || pending) return;
    setPending(true);
    setError(null);
    try {
      await onConfirm(value.trim());
      onOpenChange(false);
    } catch (reasonThrown) {
      setError(reasonThrown);
    } finally {
      setPending(false);
    }
  }

  const fieldProps = {
    label: reason?.label ?? '',
    required: reason?.required,
    hint: reason?.hint,
    error: touched && problem ? problem : undefined,
    value,
    maxLength: reason?.maxLength ?? 500,
  };

  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description={description}
      size="sm"
      busy={pending}
      footer={
        <>
          <Button onClick={() => onOpenChange(false)} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant={variant} busy={pending}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        {children}
        {reason ? (
          reason.multiline === false ? (
            <TextField {...fieldProps} onChange={(event) => setValue(event.target.value)} />
          ) : (
            <TextArea {...fieldProps} rows={3} onChange={(event) => setValue(event.target.value)} />
          )
        ) : null}
        <ErrorNotice error={error} />
      </form>
    </Modal>
  );
}
