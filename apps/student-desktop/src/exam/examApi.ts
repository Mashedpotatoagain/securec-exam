/** Typed wrappers for the student endpoints. */

import type {
  AnnouncementView,
  AuthConfig,
  ClockView,
  EventsResponse,
  JobView,
  PaperQuestion,
  PreflightReportItem,
  PreflightResult,
  Receipt,
  RevisionAck,
  RevisionUpload,
  SecurityEventReport,
  SessionView,
  StoredRevision,
  TokenBundle,
} from '@securec/shared-types';

import type { ApiClient } from '../api/client';

export class ExamApi {
  constructor(public readonly client: ApiClient) {}

  authConfig(): Promise<AuthConfig> {
    return this.client.get<AuthConfig>('/auth/config', { auth: false }).then((r) => r.data);
  }

  credentialLogin(identifier: string, credential: string, instanceId: string): Promise<TokenBundle> {
    return this.client
      .post<TokenBundle>(
        '/auth/student/credential-login',
        { identifier, credential, client_instance_id: instanceId },
        { auth: false },
      )
      .then((r) => r.data);
  }

  oidcExchange(code: string, codeVerifier: string): Promise<TokenBundle> {
    return this.client
      .post<TokenBundle>('/auth/oidc/exchange', { code, code_verifier: codeVerifier }, { auth: false })
      .then((r) => r.data);
  }

  logout(refreshToken: string): Promise<void> {
    return this.client.post('/auth/logout', { refresh_token: refreshToken }, { auth: false, timeoutMs: 5000 }).then(() => undefined);
  }

  join(body: {
    access_code: string;
    client_instance_id: string;
    client_launch_id: string;
    platform: string;
    os_version: string;
    app_version: string;
  }): Promise<SessionView> {
    return this.client.post<SessionView>('/sessions/join', body).then((r) => r.data);
  }

  session(sessionId: string): Promise<SessionView> {
    return this.client.get<SessionView>(`/sessions/${sessionId}`).then((r) => r.data);
  }

  preflight(sessionId: string, checks: PreflightReportItem[]): Promise<PreflightResult> {
    return this.client.post<PreflightResult>(`/sessions/${sessionId}/preflight`, { checks }).then((r) => r.data);
  }

  acknowledgePolicy(sessionId: string): Promise<void> {
    return this.client.post(`/sessions/${sessionId}/acknowledge-policy`).then(() => undefined);
  }

  enterWaitingRoom(sessionId: string): Promise<SessionView> {
    return this.client.post<SessionView>(`/sessions/${sessionId}/enter-waiting-room`).then((r) => r.data);
  }

  paper(sessionId: string): Promise<PaperQuestion[]> {
    return this.client.get<PaperQuestion[]>(`/sessions/${sessionId}/paper`).then((r) => r.data);
  }

  heartbeat(
    sessionId: string,
    body: { client_instance_id: string; client_time: string; current_question_id: string | null; active_edit_ms: number; idle_ms: number; unsynced_revisions: number },
  ): Promise<ClockView> {
    return this.client.post<ClockView>(`/sessions/${sessionId}/heartbeat`, body, { timeoutMs: 8000 }).then((r) => r.data);
  }

  serverTime(): Promise<string> {
    return this.client.get<{ server_time: string }>('/health/time', { auth: false, timeoutMs: 8000 }).then((r) => r.data.server_time);
  }

  saveRevisions(sessionId: string, items: RevisionUpload[]): Promise<RevisionAck[]> {
    return this.client
      .post<{ acks: RevisionAck[] }>(`/sessions/${sessionId}/revisions`, { items }, { timeoutMs: 12000 })
      .then((r) => r.data.acks);
  }

  latestRevisions(sessionId: string): Promise<StoredRevision[]> {
    return this.client.get<StoredRevision[]>(`/sessions/${sessionId}/revisions/latest`).then((r) => r.data);
  }

  setQuestionStatus(sessionId: string, questionId: string, status: 'IN_PROGRESS' | 'SUBMITTED'): Promise<Record<string, string>> {
    return this.client
      .put<{ question_status: Record<string, string> }>(`/sessions/${sessionId}/questions/${questionId}/status`, { status })
      .then((r) => r.data.question_status);
  }

  compile(body: { session_id: string; question_id: string; source: string; revision_no: number; client_request_id: string }): Promise<JobView> {
    return this.client.post<JobView>('/compile', body).then((r) => r.data);
  }

  run(body: {
    session_id: string;
    question_id: string;
    source: string;
    revision_no: number;
    client_request_id: string;
    stdin: string;
    mode: 'CUSTOM' | 'SAMPLES';
  }): Promise<JobView> {
    return this.client.post<JobView>('/run', body).then((r) => r.data);
  }

  job(jobId: string): Promise<JobView> {
    return this.client.get<JobView>(`/jobs/${jobId}`, { timeoutMs: 8000 }).then((r) => r.data);
  }

  cancelJob(jobId: string): Promise<JobView> {
    return this.client.post<JobView>(`/jobs/${jobId}/cancel`).then((r) => r.data);
  }

  sendEvents(sessionId: string, events: SecurityEventReport[]): Promise<EventsResponse> {
    return this.client.post<EventsResponse>(`/sessions/${sessionId}/events`, { events }, { timeoutMs: 10000 }).then((r) => r.data);
  }

  submit(sessionId: string, idempotencyKey: string, finalSources: RevisionUpload[]): Promise<{ receipt: Receipt; newlyFinalized: boolean }> {
    return this.client
      .post<Receipt>(`/sessions/${sessionId}/submit`, { idempotency_key: idempotencyKey, final_sources: finalSources }, { timeoutMs: 20000 })
      .then((r) => ({ receipt: r.data, newlyFinalized: Boolean(r.meta.newly_finalized) }));
  }

  receipt(sessionId: string): Promise<Receipt> {
    return this.client.get<Receipt>(`/sessions/${sessionId}/receipt`).then((r) => r.data);
  }

  emergencyExit(sessionId: string, reason: string): Promise<void> {
    return this.client.post(`/sessions/${sessionId}/emergency-exit`, { reason }, { timeoutMs: 5000 }).then(() => undefined);
  }

  requestAssistance(sessionId: string, message: string): Promise<void> {
    return this.client.post(`/sessions/${sessionId}/assistance`, { message }).then(() => undefined);
  }

  announcements(sessionId: string, after?: string): Promise<AnnouncementView[]> {
    const query = after ? `?after=${encodeURIComponent(after)}` : '';
    return this.client.get<AnnouncementView[]>(`/sessions/${sessionId}/announcements${query}`).then((r) => r.data);
  }

  /** What has been recorded against the student's own session. */
  incidents(sessionId: string): Promise<IncidentRecord[]> {
    return this.client.get<IncidentRecord[]>(`/sessions/${sessionId}/incidents`).then((r) => r.data);
  }

  /** Append the student's objection to one of those incidents. */
  contestIncident(sessionId: string, incidentId: string, statement: string): Promise<void> {
    return this.client.post(`/sessions/${sessionId}/incidents/${incidentId}/contest`, { statement }).then(() => undefined);
  }
}

export interface IncidentRecord {
  id: string;
  category: string;
  status: string;
  event_count: number;
  enforcement_action: string;
  opened_at: string | null;
  summary: string;
}
