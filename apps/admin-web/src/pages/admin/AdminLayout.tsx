import { Suspense } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { Loading } from '../../components/Feedback';
import { PageHeader } from '../../components/Layout';
import { useDocumentTitle } from '../../hooks/useNow';

const SECTIONS = [
  { path: 'users', label: 'Users' },
  { path: 'courses', label: 'Courses' },
  { path: 'settings', label: 'Institution settings' },
  { path: 'system', label: 'System status' },
  { path: 'audit', label: 'Audit log' },
];

const TAB_LINK = ({ isActive }: { isActive: boolean }) =>
  `inline-block border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap no-underline ${
    isActive ? 'border-accent text-ink' : 'border-transparent text-ink-muted hover:border-line-strong hover:text-ink'
  }`;

export function AdminLayout() {
  useDocumentTitle('Administration');
  return (
    <div>
      <PageHeader title="Administration" subtitle="Accounts, courses, institution settings and the health of the system." />
      <nav aria-label="Administration sections" className="mb-4 overflow-x-auto border-b border-line">
        <ul className="flex min-w-max gap-1">
          {SECTIONS.map((section) => (
            <li key={section.path}>
              <NavLink to={section.path} className={TAB_LINK}>
                {section.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <Suspense fallback={<Loading />}>
        <Outlet />
      </Suspense>
    </div>
  );
}
