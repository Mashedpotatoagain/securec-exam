import type { ReactNode } from 'react';
import type { Tone } from '../lib/labels';
import { problemsFromDetails } from '../lib/problems';
import { ApiError, errorMessage } from '../services/apiClient';
import { Button } from './Button';

const TONES: Record<Tone, string> = {
  neutral: 'border-line bg-raised text-ink',
  info: 'border-info-fg/40 bg-info-bg text-info-fg',
  success: 'border-success-fg/40 bg-success-bg text-success-fg',
  warning: 'border-warning-fg/40 bg-warning-bg text-warning-fg',
  danger: 'border-danger-fg/40 bg-danger-bg text-danger-fg',
};

const PREFIX: Record<Tone, string> = {
  neutral: 'Note',
  info: 'Note',
  success: 'Done',
  warning: 'Warning',
  danger: 'Error',
};

export interface NoticeProps {
  tone?: Tone;
  title?: ReactNode;
  children?: ReactNode;
  /** `alert` interrupts a screen reader; use it for errors that follow a user action. */
  role?: 'alert' | 'status' | 'note';
  className?: string;
  action?: ReactNode;
}

export function Notice({ tone = 'info', title, children, role = 'note', className = '', action }: NoticeProps) {
  return (
    <div role={role} className={`rounded-md border px-3 py-2 text-sm ${TONES[tone]} ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-semibold">
            {PREFIX[tone]}
            {title ? ': ' : null}
            {title}
          </p>
          {children ? <div className="mt-0.5">{children}</div> : null}
        </div>
        {action}
      </div>
    </div>
  );
}

/** Shows an API failure: the server's message, any listed problems, and the request identifier for support. */
export function ErrorNotice({ error, onRetry, className = '' }: { error: unknown; onRetry?: () => void; className?: string }) {
  if (!error) return null;
  const problems = error instanceof ApiError ? problemsFromDetails(error.details) : [];
  const requestId = error instanceof ApiError ? error.requestId : null;
  return (
    <Notice
      tone="danger"
      role="alert"
      title={errorMessage(error)}
      className={className}
      action={
        onRetry ? (
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        ) : undefined
      }
    >
      {problems.length > 0 ? (
        <ul className="list-disc pl-5">
          {problems.map((problem, index) => (
            <li key={index}>{problem}</li>
          ))}
        </ul>
      ) : null}
      {requestId ? <p className="mt-1 text-xs">Reference for support: {requestId}</p> : null}
    </Notice>
  );
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <p role="status" className="flex items-center gap-2 py-6 text-sm text-ink-muted">
      <span aria-hidden="true" className="inline-block size-4 animate-spin rounded-full border-2 border-line-strong border-t-transparent" />
      {label}
    </p>
  );
}

export function EmptyState({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-line-strong px-4 py-8 text-center">
      <p className="font-medium text-ink">{title}</p>
      {children ? <div className="mt-1 text-sm text-ink-muted">{children}</div> : null}
    </div>
  );
}

/**
 * Standard body for a loaded resource: a spinner first, the error with a retry
 * button if loading failed and there is nothing to show, otherwise the content.
 */
export function ResourceView<T>({
  resource,
  children,
  label,
}: {
  resource: { data: T | undefined; error: unknown; loading: boolean; reload: () => void };
  children: (data: T) => ReactNode;
  label?: string;
}) {
  if (resource.data !== undefined) {
    return (
      <>
        {resource.error ? <ErrorNotice error={resource.error} onRetry={resource.reload} className="mb-3" /> : null}
        {children(resource.data)}
      </>
    );
  }
  if (resource.error) return <ErrorNotice error={resource.error} onRetry={resource.reload} />;
  return <Loading label={label} />;
}
