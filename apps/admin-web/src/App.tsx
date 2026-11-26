import { lazy, Suspense, type ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Button } from './components/Button';
import { Loading, Notice } from './components/Feedback';
import { AppShell } from './components/Layout';
import { isStaff, isSystemAdmin } from './lib/capabilities';
import { AuthCallbackPage } from './pages/AuthCallbackPage';
import { ChangePasswordPage } from './pages/ChangePasswordPage';
import { ExamsPage } from './pages/ExamsPage';
import { SignInPage } from './pages/SignInPage';
import { useAuth } from './services/auth';

// The examination and administration areas load on demand, as separate files
// from this origin (the Content Security Policy allows nothing else).
const ExamLayout = lazy(() => import('./pages/exam/ExamLayout').then((module) => ({ default: module.ExamLayout })));
const ExamIndex = lazy(() => import('./pages/exam/ExamLayout').then((module) => ({ default: module.ExamIndex })));
const SetupTab = lazy(() => import('./pages/exam/SetupTab').then((module) => ({ default: module.SetupTab })));
const QuestionsTab = lazy(() => import('./pages/exam/QuestionsTab').then((module) => ({ default: module.QuestionsTab })));
const RosterTab = lazy(() => import('./pages/exam/RosterTab').then((module) => ({ default: module.RosterTab })));
const StaffTab = lazy(() => import('./pages/exam/StaffTab').then((module) => ({ default: module.StaffTab })));
const PolicyTab = lazy(() => import('./pages/exam/PolicyTab').then((module) => ({ default: module.PolicyTab })));
const MonitorTab = lazy(() => import('./pages/exam/MonitorTab').then((module) => ({ default: module.MonitorTab })));
const StudentDetailPage = lazy(() => import('./pages/exam/StudentDetailPage').then((module) => ({ default: module.StudentDetailPage })));
const IncidentsTab = lazy(() => import('./pages/exam/IncidentsTab').then((module) => ({ default: module.IncidentsTab })));
const SubmissionsTab = lazy(() => import('./pages/exam/SubmissionsTab').then((module) => ({ default: module.SubmissionsTab })));
const SimilarityTab = lazy(() => import('./pages/exam/SimilarityTab').then((module) => ({ default: module.SimilarityTab })));
const ExtensionsTab = lazy(() => import('./pages/exam/ExtensionsTab').then((module) => ({ default: module.ExtensionsTab })));
const AuditTab = lazy(() => import('./pages/exam/AuditTab').then((module) => ({ default: module.AuditTab })));
const AdminLayout = lazy(() => import('./pages/admin/AdminLayout').then((module) => ({ default: module.AdminLayout })));
const UsersPage = lazy(() => import('./pages/admin/UsersPage').then((module) => ({ default: module.UsersPage })));
const CoursesPage = lazy(() => import('./pages/admin/CoursesPage').then((module) => ({ default: module.CoursesPage })));
const SettingsPage = lazy(() => import('./pages/admin/SettingsPage').then((module) => ({ default: module.SettingsPage })));
const SystemPage = lazy(() => import('./pages/admin/SystemPage').then((module) => ({ default: module.SystemPage })));
const AuditLogPage = lazy(() => import('./pages/admin/AuditLogPage').then((module) => ({ default: module.AuditLogPage })));

function CenteredCard({ children }: { children: ReactNode }) {
  return (
    <main id="main" tabIndex={-1} className="mx-auto flex min-h-screen w-full max-w-md flex-col justify-center px-4 py-8">
      {children}
    </main>
  );
}

/** Everything behind sign-in. A forced password change replaces every page until it is done. */
function Protected() {
  const { status, user, signOut } = useAuth();
  const location = useLocation();

  if (status === 'loading') {
    return (
      <CenteredCard>
        <Loading label="Restoring your session…" />
      </CenteredCard>
    );
  }
  if (status === 'signed-out' || !user) {
    return <Navigate to="/signin" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }
  if (user.must_change_password) {
    return (
      <CenteredCard>
        <ChangePasswordPage forced />
      </CenteredCard>
    );
  }
  if (!isStaff(user.roles)) {
    return (
      <CenteredCard>
        <h1 className="mb-3 text-xl font-semibold">This portal is for staff</h1>
        <Notice tone="warning" title="Your account has no staff role">
          Students take examinations in the SecureC Exam desktop application. If you should have staff access, ask a system
          administrator.
        </Notice>
        <div className="mt-4">
          <Button onClick={() => void signOut()}>Sign out</Button>
        </div>
      </CenteredCard>
    );
  }
  return <AppShell />;
}

function AdminOnly({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!isSystemAdmin(user?.roles)) {
    return (
      <Notice tone="warning" title="Administration is limited to system administrators">
        Your account does not have this role.
      </Notice>
    );
  }
  return <>{children}</>;
}

function NotFound() {
  return (
    <div>
      <h1 className="mb-2 text-xl font-semibold">Page not found</h1>
      <p className="text-ink-muted">The address does not match any page in this portal.</p>
    </div>
  );
}

export function App() {
  return (
    <Suspense
      fallback={
        <div className="px-4 py-6">
          <Loading />
        </div>
      }
    >
      <Routes>
        <Route
          path="/signin"
          element={
            <CenteredCard>
              <SignInPage />
            </CenteredCard>
          }
        />
        <Route
          path="/auth/callback"
          element={
            <CenteredCard>
              <AuthCallbackPage />
            </CenteredCard>
          }
        />
        <Route element={<Protected />}>
          <Route index element={<Navigate to="/exams" replace />} />
          <Route path="exams" element={<ExamsPage />} />
          <Route path="exams/:examId" element={<ExamLayout />}>
            <Route index element={<ExamIndex />} />
            <Route path="setup" element={<SetupTab />} />
            <Route path="questions" element={<QuestionsTab />} />
            <Route path="roster" element={<RosterTab />} />
            <Route path="staff" element={<StaffTab />} />
            <Route path="policy" element={<PolicyTab />} />
            <Route path="monitor" element={<MonitorTab />} />
            <Route path="monitor/sessions/:sessionId" element={<StudentDetailPage />} />
            <Route path="incidents" element={<IncidentsTab />} />
            <Route path="incidents/:incidentId" element={<IncidentsTab />} />
            <Route path="submissions" element={<SubmissionsTab />} />
            <Route path="similarity" element={<SimilarityTab />} />
            <Route path="extensions" element={<ExtensionsTab />} />
            <Route path="audit" element={<AuditTab />} />
          </Route>
          <Route
            path="admin"
            element={
              <AdminOnly>
                <AdminLayout />
              </AdminOnly>
            }
          >
            <Route index element={<Navigate to="users" replace />} />
            <Route path="users" element={<UsersPage />} />
            <Route path="courses" element={<CoursesPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="system" element={<SystemPage />} />
            <Route path="audit" element={<AuditLogPage />} />
          </Route>
          <Route path="account/password" element={<ChangePasswordPage />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
