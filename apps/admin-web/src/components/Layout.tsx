import { Suspense, type ReactNode } from 'react';
import { Link, NavLink, Outlet } from 'react-router-dom';
import { isSystemAdmin } from '../lib/capabilities';
import { roleLabel } from '../lib/labels';
import { useAuth } from '../services/auth';
import { Button } from './Button';
import { Loading } from './Feedback';

const NAV_LINK = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-2.5 py-1.5 text-sm font-medium ${isActive ? 'bg-neutral-bg text-ink underline underline-offset-4' : 'text-ink-muted hover:bg-raised hover:text-ink'}`;

/** Page frame for signed-in staff: skip link, top bar, main region. */
export function AppShell() {
  const { user, signOut } = useAuth();
  const roles = user?.roles ?? [];

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-link"
      >
        Skip to main content
      </a>
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-[110rem] flex-wrap items-center gap-x-4 gap-y-2 px-3 py-2 sm:px-5">
          <Link to="/exams" className="text-base font-semibold text-ink no-underline">
            SecureC Exam
          </Link>
          <nav aria-label="Main" className="flex flex-wrap items-center gap-1">
            <NavLink to="/exams" className={NAV_LINK}>
              Examinations
            </NavLink>
            {isSystemAdmin(roles) ? (
              <NavLink to="/admin" className={NAV_LINK}>
                Administration
              </NavLink>
            ) : null}
          </nav>
          <div className="ml-auto flex flex-wrap items-center gap-3 text-sm">
            <span className="text-ink-muted">
              <span className="font-medium text-ink">{user?.full_name}</span>
              {roles.length > 0 ? ` · ${roles.map(roleLabel).join(', ')}` : ''}
            </span>
            <Link to="/account/password" className="text-sm">
              Change password
            </Link>
            <Button size="sm" onClick={() => void signOut()}>
              Sign out
            </Button>
          </div>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[110rem] flex-1 px-3 py-4 sm:px-5">
        <Suspense fallback={<Loading />}>
          <Outlet />
        </Suspense>
      </main>
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold text-ink">{title}</h1>
        {subtitle ? <p className="mt-0.5 text-sm text-ink-muted">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

/** A titled block of content. `level` picks the heading element so the outline stays correct. */
export function Section({
  title,
  description,
  actions,
  children,
  level = 2,
  className = '',
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  level?: 2 | 3;
  className?: string;
}) {
  const Heading = level === 2 ? 'h2' : 'h3';
  return (
    <section className={`min-w-0 rounded-lg border border-line bg-surface ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-3 py-2.5">
        <div className="min-w-0">
          <Heading className={level === 2 ? 'text-base font-semibold text-ink' : 'text-sm font-semibold text-ink'}>{title}</Heading>
          {description ? <p className="mt-0.5 text-xs text-ink-muted">{description}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      <div className="p-3">{children}</div>
    </section>
  );
}

/** Label and value pairs, for read-only details. */
export function DescriptionList({ items, columns = 2 }: { items: readonly { label: string; value: ReactNode }[]; columns?: 1 | 2 | 3 }) {
  const grid = columns === 3 ? 'sm:grid-cols-2 lg:grid-cols-3' : columns === 2 ? 'sm:grid-cols-2' : '';
  return (
    <dl className={`grid gap-x-6 gap-y-2 ${grid}`}>
      {items.map((item) => (
        <div key={item.label} className="min-w-0">
          <dt className="text-xs font-medium text-ink-muted">{item.label}</dt>
          <dd className="text-sm break-words text-ink">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
