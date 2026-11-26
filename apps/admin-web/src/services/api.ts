/**
 * Typed wrappers for every endpoint the portal calls.
 *
 * Paths and bodies follow `services/backend/app/api/v1/*.py`. Keeping them in
 * one file makes a contract change a one-file review.
 */
import type { AuthConfig, ExamStatus, MonitorRow, OverviewCounts, Role, TokenBundle, UserInfo } from '@securec/shared-types';
import type {
  Announcement,
  AssignmentPreview,
  AssistanceRequest,
  AuditEntry,
  Course,
  CreatedUser,
  Exam,
  ExamCreateInput,
  ExamDetail,
  ExamPatchInput,
  Extension,
  Group,
  Incident,
  IncidentDetail,
  InstitutionSetting,
  IssuedCredential,
  Page,
  Policy,
  PolicyBundle,
  PreflightWaiver,
  Question,
  QuestionInput,
  Readiness,
  RetentionReport,
  Revision,
  RosterImportResult,
  RosterPreview,
  RosterStudent,
  SessionCode,
  SessionDetail,
  SimilarityReport,
  StaffAssignInput,
  StaffAssignment,
  SubmissionFile,
  SubmissionRow,
  SystemStatus,
  TestCase,
  TestCaseInput,
  UserCreateInput,
} from '../types/api';
import type { ApiClient, Download, Query } from './apiClient';
import { api as defaultClient } from './session';

function toPage<T>(envelope: { data: T[]; meta: Record<string, unknown> }, fallbackSize: number): Page<T> {
  const number = (value: unknown, fallback: number) => (typeof value === 'number' ? value : fallback);
  return {
    items: envelope.data,
    page: number(envelope.meta.page, 1),
    page_size: number(envelope.meta.page_size, fallbackSize),
    total: number(envelope.meta.total, envelope.data.length),
  };
}

export function createApi(client: ApiClient) {
  const page = async <T>(path: string, query: Query, signal?: AbortSignal): Promise<Page<T>> =>
    toPage(await client.getEnvelope<T[]>(path, query, signal), Number(query.page_size ?? 50));

  return {
    // ----- authentication ---------------------------------------------------
    authConfig: (signal?: AbortSignal) => client.request<AuthConfig>('GET', '/auth/config', { auth: false, signal }).then((r) => r.data),
    login: (email: string, password: string) =>
      client.post<TokenBundle>('/auth/login', { email, password, client_kind: 'web' }, { auth: false }),
    logout: (refreshToken: string) => client.post<{ signed_out: boolean }>('/auth/logout', { refresh_token: refreshToken }, { auth: false }),
    me: (signal?: AbortSignal) => client.get<UserInfo>('/auth/me', undefined, signal),
    changePassword: (currentPassword: string, newPassword: string) =>
      client.post<TokenBundle>('/auth/change-password', { current_password: currentPassword, new_password: newPassword }),
    oidcExchange: (code: string, codeVerifier: string) =>
      client.post<TokenBundle>('/auth/oidc/exchange', { code, code_verifier: codeVerifier }, { auth: false }),

    // ----- examinations -----------------------------------------------------
    listExams: (signal?: AbortSignal) => client.get<Exam[]>('/exams', undefined, signal),
    createExam: (input: ExamCreateInput) => client.post<Exam>('/exams', input),
    getExam: (examId: string, signal?: AbortSignal) => client.get<ExamDetail>(`/exams/${examId}`, undefined, signal),
    updateExam: (examId: string, changes: ExamPatchInput) => client.patch<Exam>(`/exams/${examId}`, changes),
    regenerateAccessCode: (examId: string, ttlMinutes: number | null) =>
      client.post<{ access_code: string; access_code_expires_at: string | null }>(`/exams/${examId}/access-code`, {
        ttl_minutes: ttlMinutes,
      }),
    publishExam: (examId: string) => client.post<Exam>(`/exams/${examId}/publish`),
    startExam: (examId: string) => client.post<Exam & { admitted: number }>(`/exams/${examId}/start`),
    pauseExam: (examId: string, reason: string) => client.post<Exam>(`/exams/${examId}/pause`, { reason }),
    resumeExam: (examId: string) => client.post<Exam>(`/exams/${examId}/resume`),
    endExam: (examId: string, reason: string) =>
      client.post<Exam & { settled: Record<string, number> }>(`/exams/${examId}/end`, { reason }),
    cancelExam: (examId: string, reason: string) =>
      client.post<Exam & { settled: Record<string, number> }>(`/exams/${examId}/cancel`, { reason }),

    // ----- policy -----------------------------------------------------------
    getPolicy: (examId: string, signal?: AbortSignal) => client.get<PolicyBundle>(`/exams/${examId}/policy`, undefined, signal),
    updatePolicy: (examId: string, changes: Partial<Policy>) => client.put<Policy>(`/exams/${examId}/policy`, changes),

    // ----- questions --------------------------------------------------------
    listQuestions: (examId: string, signal?: AbortSignal) => client.get<Question[]>(`/exams/${examId}/questions`, undefined, signal),
    createQuestion: (examId: string, input: QuestionInput) => client.post<Question>(`/exams/${examId}/questions`, input),
    updateQuestion: (questionId: string, changes: Partial<QuestionInput>) => client.patch<Question>(`/questions/${questionId}`, changes),
    deleteQuestion: (questionId: string) => client.delete<{ deleted: boolean }>(`/questions/${questionId}`),
    createTestCase: (questionId: string, input: TestCaseInput) => client.post<TestCase>(`/questions/${questionId}/test-cases`, input),
    updateTestCase: (caseId: string, input: TestCaseInput) => client.put<TestCase>(`/test-cases/${caseId}`, input),
    deleteTestCase: (caseId: string) => client.delete<{ deleted: boolean }>(`/test-cases/${caseId}`),
    assignmentPreview: (examId: string, userId: string) =>
      client.get<AssignmentPreview>(`/exams/${examId}/assignment-preview`, { user_id: userId }),
    setAssignment: (examId: string, userId: string, questionIds: string[]) =>
      client.put<{ assigned: number }>(`/exams/${examId}/assignments/${userId}`, { question_ids: questionIds }),

    // ----- roster -----------------------------------------------------------
    listRoster: (examId: string, query: { q?: string; page?: number; page_size?: number } = {}, signal?: AbortSignal) =>
      page<RosterStudent>(`/exams/${examId}/roster`, { page_size: 100, ...query }, signal),
    previewRoster: (examId: string, file: File) => client.upload<RosterPreview>(`/exams/${examId}/roster/preview`, file),
    importRoster: (examId: string, file: File) => client.upload<RosterImportResult>(`/exams/${examId}/roster/import`, file),
    removeFromRoster: (examId: string, userId: string) => client.delete<{ removed: boolean }>(`/exams/${examId}/roster/${userId}`),
    issueCredentials: (examId: string, body: { user_ids?: string[]; regenerate?: boolean }) =>
      client.post<IssuedCredential[]>(`/exams/${examId}/roster/credentials`, body),
    listGroups: (examId: string, signal?: AbortSignal) => client.get<Group[]>(`/exams/${examId}/groups`, undefined, signal),

    // ----- staff ------------------------------------------------------------
    listStaff: (examId: string, signal?: AbortSignal) => client.get<StaffAssignment[]>(`/exams/${examId}/staff`, undefined, signal),
    assignStaff: (examId: string, input: StaffAssignInput) => client.post<{ assigned: boolean }>(`/exams/${examId}/staff`, input),
    removeStaff: (examId: string, userId: string) => client.delete<{ removed: boolean }>(`/exams/${examId}/staff/${userId}`),

    // ----- extensions and exceptions ----------------------------------------
    listExtensions: (examId: string, signal?: AbortSignal) => client.get<Extension[]>(`/exams/${examId}/extensions`, undefined, signal),
    grantExtension: (examId: string, body: { user_id: string; minutes: number; reason: string }) =>
      client.post<{ granted: boolean; sessions_updated: number }>(`/exams/${examId}/extensions`, body),
    listWaivers: (examId: string, signal?: AbortSignal) =>
      client.get<PreflightWaiver[]>(`/exams/${examId}/preflight-exceptions`, undefined, signal),
    grantWaiver: (examId: string, body: { user_id: string; check_key: string; reason: string }) =>
      client.post<{ granted: boolean }>(`/exams/${examId}/preflight-exceptions`, body),

    // ----- monitoring -------------------------------------------------------
    overview: (examId: string, signal?: AbortSignal) =>
      client.get<{ counts: OverviewCounts; server_time: string; exam_status: ExamStatus }>(`/exams/${examId}/overview`, undefined, signal),
    monitorPage: (examId: string, pageNumber: number, pageSize: number, signal?: AbortSignal) =>
      page<MonitorRow>(`/exams/${examId}/monitor`, { include_absent: true, page: pageNumber, page_size: pageSize }, signal),
    listAnnouncements: (examId: string, signal?: AbortSignal) =>
      client.get<Announcement[]>(`/exams/${examId}/announcements`, undefined, signal),
    announce: (examId: string, body: string) => client.post<{ id: string; created_at: string }>(`/exams/${examId}/announcements`, { body }),
    listAssistance: (examId: string, status = '', signal?: AbortSignal) =>
      client.get<AssistanceRequest[]>(`/exams/${examId}/assistance`, { status }, signal),
    respondAssistance: (examId: string, requestId: string, body: { response: string; status: 'ACKNOWLEDGED' | 'RESOLVED' }) =>
      client.post<{ id: string; status: string }>(`/exams/${examId}/assistance/${requestId}/respond`, body),
    examAudit: (examId: string, pageNumber: number, pageSize: number, signal?: AbortSignal) =>
      page<AuditEntry>(`/exams/${examId}/audit`, { page: pageNumber, page_size: pageSize }, signal),

    // ----- one session ------------------------------------------------------
    sessionDetail: (sessionId: string, signal?: AbortSignal) => client.get<SessionDetail>(`/sessions/${sessionId}/detail`, undefined, signal),
    /** Audited on the server: call only when a person asks to see the code. */
    sessionCode: (sessionId: string, includeQuarantined: boolean) =>
      client.get<SessionCode>(`/sessions/${sessionId}/code`, { include_quarantined: includeQuarantined }),
    /** Audited on the server. */
    sessionRevisions: (sessionId: string, questionId: string) =>
      client.get<Revision[]>(`/sessions/${sessionId}/revisions`, { question_id: questionId }),
    messageSession: (sessionId: string, body: string, warning: boolean) =>
      client.post<{ id: string }>(`/sessions/${sessionId}/message`, { body, warning }),
    suspendSession: (sessionId: string, reason: string) => client.post<MonitorRow>(`/sessions/${sessionId}/suspend`, { reason }),
    resumeSession: (sessionId: string, reason: string) => client.post<MonitorRow>(`/sessions/${sessionId}/resume`, { reason }),
    approveRecovery: (sessionId: string, reason: string) => client.post<MonitorRow>(`/sessions/${sessionId}/approve-recovery`, { reason }),
    admitSession: (sessionId: string, reason: string) => client.post<MonitorRow>(`/sessions/${sessionId}/admit`, { reason }),
    finalizeSession: (sessionId: string, reason: string) => client.post<MonitorRow>(`/sessions/${sessionId}/finalize`, { reason }),
    reinstateSession: (sessionId: string, reason: string) => client.post<MonitorRow>(`/sessions/${sessionId}/reinstate`, { reason }),
    recoverySubmission: (sessionId: string, revisionIds: string[], reason: string) =>
      client.post<{ receipt_code: string; submission_id: string }>(`/sessions/${sessionId}/recovery-submission`, {
        revision_ids: revisionIds,
        reason,
      }),

    // ----- incidents --------------------------------------------------------
    listIncidents: (
      examId: string,
      query: { status?: string; category?: string; severity?: string; session_id?: string; open_only?: boolean; page?: number; page_size?: number },
      signal?: AbortSignal,
    ) => page<Incident>(`/exams/${examId}/incidents`, { page_size: 50, ...query }, signal),
    getIncident: (incidentId: string, signal?: AbortSignal) => client.get<IncidentDetail>(`/incidents/${incidentId}`, undefined, signal),
    reviewIncident: (incidentId: string, decision: string, notes: string) =>
      client.post<{ review_id: string; status: string }>(`/incidents/${incidentId}/reviews`, { decision, notes }),

    // ----- submissions ------------------------------------------------------
    listSubmissions: (
      examId: string,
      query: {
        q?: string;
        group_id?: string;
        question?: string;
        compile_status?: string;
        submission_type?: string;
        include_superseded?: boolean;
        sort?: string;
        order?: 'asc' | 'desc';
        page?: number;
        page_size?: number;
      },
      signal?: AbortSignal,
    ) => page<SubmissionRow>(`/exams/${examId}/submissions`, { page_size: 100, ...query }, signal),
    /** Audited on the server: call only when a person asks to see the code. */
    viewSubmissionFile: (fileId: string) => client.get<SubmissionFile>(`/submission-files/${fileId}`),
    downloadSubmissionFile: (fileId: string): Promise<Download> => client.download(`/submission-files/${fileId}/download`),
    evaluateFile: (fileId: string, marksAwarded: number | null, notes: string) =>
      client.put<{ file_id: string; marks_awarded: number | null; evaluator_notes: string }>(`/submission-files/${fileId}/evaluation`, {
        marks_awarded: marksAwarded,
        notes,
      }),
    exportZip: (examId: string, scope: { group_id?: string; user_id?: string } = {}): Promise<Download> =>
      client.download(`/exports/exams/${examId}/zip`, scope),
    exportCsv: (examId: string, groupId?: string): Promise<Download> =>
      client.download(`/exports/exams/${examId}/summary.csv`, { group_id: groupId }),
    exportXlsx: (examId: string, groupId?: string): Promise<Download> =>
      client.download(`/exports/exams/${examId}/summary.xlsx`, { group_id: groupId }),
    exportIncidents: (examId: string): Promise<Download> => client.download(`/exports/exams/${examId}/incidents.csv`),

    // ----- similarity -------------------------------------------------------
    listSimilarity: (examId: string, signal?: AbortSignal) => client.get<SimilarityReport[]>(`/exams/${examId}/similarity`, undefined, signal),
    runSimilarity: (examId: string, questionId: string, threshold: number) =>
      client.post<SimilarityReport>(`/exams/${examId}/similarity`, { question_id: questionId, threshold }),
    getSimilarity: (reportId: string, signal?: AbortSignal) => client.get<SimilarityReport>(`/similarity/${reportId}`, undefined, signal),

    // ----- administration ---------------------------------------------------
    listUsers: (query: { q?: string; role?: Role | ''; page?: number; page_size?: number } = {}, signal?: AbortSignal) =>
      page<UserInfo>('/users', { page_size: 50, ...query }, signal),
    createUser: (input: UserCreateInput) => client.post<CreatedUser>('/users', input),
    updateUser: (userId: string, changes: { full_name?: string; roles?: Role[]; is_active?: boolean }) =>
      client.patch<UserInfo>(`/users/${userId}`, changes),
    resetPassword: (userId: string) => client.post<{ temporary_password: string }>(`/users/${userId}/reset-password`),
    listCourses: (signal?: AbortSignal) => client.get<Course[]>('/courses', undefined, signal),
    createCourse: (input: { code: string; name: string; semester: string | null }) => client.post<Course>('/courses', input),
    assignInstructor: (courseId: string, userId: string) => client.post<Course>(`/courses/${courseId}/instructors`, { user_id: userId }),
    removeInstructor: (courseId: string, userId: string) =>
      client.delete<{ removed: boolean }>(`/courses/${courseId}/instructors/${userId}`),
    listSettings: (signal?: AbortSignal) => client.get<InstitutionSetting[]>('/settings', undefined, signal),
    updateSetting: (key: string, value: string | number) =>
      client.put<{ key: string; value: string | number }>(`/settings/${encodeURIComponent(key)}`, { value }),
    /** Applies the retention periods to finished examinations now. Deletes data; the run is audited. */
    runRetention: () => client.post<RetentionReport>('/admin/retention/run'),
    systemStatus: (signal?: AbortSignal) => client.get<SystemStatus>('/admin/system', undefined, signal),
    /** Answers 503 with the same body when not ready; that is a result here, not a failure. */
    readiness: (signal?: AbortSignal) =>
      client.request<Readiness>('GET', '/health/ready', { auth: false, signal, allowStatus: [503] }).then((r) => r.data),
    auditLog: (
      query: { action?: string; actor_id?: string; exam_id?: string; page?: number; page_size?: number },
      signal?: AbortSignal,
    ) => page<AuditEntry>('/audit-logs', { page_size: 100, ...query }, signal),
  };
}

export type Api = ReturnType<typeof createApi>;

export const backend: Api = createApi(defaultClient);
