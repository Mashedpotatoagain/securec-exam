import type { ExamStatus } from '@securec/shared-types';
import { Suspense, useCallback, useMemo } from 'react';
import { Link, Navigate, NavLink, Outlet, useLocation, useOutletContext, useParams } from 'react-router-dom';
import { Badge, StatusBadge } from '../../components/Badge';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { useDocumentTitle } from '../../hooks/useNow';
import { useResource } from '../../hooks/useResource';
import { defaultTab, isTabVisible, visibleTabs } from '../../lib/capabilities';
import { formatDateTime, formatDuration } from '../../lib/format';
import { describeExamStatus } from '../../lib/labels';
import { backend } from '../../services/api';
import type { ExamDetail } from '../../types/api';

export interface ExamContext {
  exam: ExamDetail;
  /** Fetch the examination again, after something that changes its status, counts or access code. */
  reload: () => void;
  /** Apply a status the server pushed over the monitoring socket. */
  setStatus: (status: ExamStatus) => void;
}

export function useExam(): ExamContext {
  return useOutletContext<ExamContext>();
}

/** Opening an examination lands on the tab that matches the caller's job. */
export function ExamIndex() {
  const { exam } = useExam();
  const tab = defaultTab(exam.capabilities);
  if (!tab) {
    return (
      <Notice tone="warning" title="Nothing to show">
        You have access to this examination but no permissions on it. Ask the instructor to check your assignment.
      </Notice>
    );
  }
  return <Navigate to={tab} replace />;
}

const TAB_LINK = ({ isActive }: { isActive: boolean }) =>
  `inline-block border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap no-underline ${
    isActive ? 'border-accent text-ink' : 'border-transparent text-ink-muted hover:border-line-strong hover:text-ink'
  }`;

export function ExamLayout() {
  const { examId = '' } = useParams();
  return <ExamFrame key={examId} examId={examId} />;
}

function ExamFrame({ examId }: { examId: string }) {
  const location = useLocation();
  const resource = useResource((signal) => backend.getExam(examId, signal), [examId]);
  const exam = resource.data;
  useDocumentTitle(exam?.name ?? 'Examination');

  const { reload, setData } = resource;
  const setStatus = useCallback(
    (status: ExamStatus) => {
      setData((current) => (current && current.status !== status ? { ...current, status } : current));
      // Timestamps and the access code may have changed along with the status.
      reload();
    },
    [reload, setData],
  );

  const context = useMemo<ExamContext | null>(() => (exam ? { exam, reload, setStatus } : null), [exam, reload, setStatus]);

  if (!exam || !context) {
    if (resource.error) {
      return (
        <div>
          <ErrorNotice error={resource.error} onRetry={resource.reload} />
          <p className="mt-3">
            <Link to="/exams">Back to examinations</Link>
          </p>
        </div>
      );
    }
    return <Loading label="Loading the examination…" />;
  }

  const tabs = visibleTabs(exam.capabilities);
  const segment = location.pathname.split('/')[3] ?? '';
  const permitted = segment === '' || isTabVisible(exam.capabilities, segment);

  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-ink-muted">
        <Link to="/exams">Examinations</Link>
        <span aria-hidden="true"> / </span>
        <span>{exam.course?.code ?? 'Examination'}</span>
      </nav>
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="text-xl font-semibold text-ink">{exam.name}</h1>
        <StatusBadge status={describeExamStatus(exam.status)} />
        {exam.is_mock ? <Badge tone="info">Mock</Badge> : null}
        <p className="w-full text-sm text-ink-muted">
          {exam.course ? `${exam.course.code} · ${exam.course.name} · ` : ''}
          {formatDuration(exam.duration_minutes * 60)}
          {exam.scheduled_start ? ` · scheduled ${formatDateTime(exam.scheduled_start)}` : ''}
          {` · ${exam.question_count} ${exam.question_count === 1 ? 'question' : 'questions'} · ${exam.candidate_count} ${
            exam.candidate_count === 1 ? 'student' : 'students'
          }`}
        </p>
      </div>

      <nav aria-label="Examination sections" className="mb-4 overflow-x-auto border-b border-line">
        <ul className="flex min-w-max gap-1">
          {tabs.map((tab) => (
            <li key={tab.path}>
              <NavLink to={tab.path} className={TAB_LINK}>
                {tab.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>

      <ErrorNotice error={resource.error} onRetry={resource.reload} className="mb-3" />
      {permitted ? (
        <Suspense fallback={<Loading />}>
          <Outlet context={context} />
        </Suspense>
      ) : (
        <Notice tone="warning" title="You do not have access to this section">
          Your role on this examination does not include it.
        </Notice>
      )}
    </div>
  );
}
