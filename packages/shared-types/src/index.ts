/**
 * Types shared by the desktop client and the admin portal.
 *
 * These mirror the backend's enumerations (services/backend/app/enums.py) and
 * the JSON it returns. The server remains the source of truth: a client must
 * tolerate values it does not know (see `isKnown`).
 */

export const SESSION_STATES = [
  'REGISTERED',
  'AUTHENTICATED',
  'PREFLIGHT_PENDING',
  'PREFLIGHT_FAILED',
  'WAITING_ROOM',
  'EXAM_ACTIVE',
  'TEMPORARILY_DISCONNECTED',
  'EXAM_SUSPENDED',
  'RECOVERY_PENDING',
  'SUBMISSION_PENDING',
  'SUBMITTED',
  'AUTO_SUBMITTED',
  'AUTO_FINALIZED',
  'EXAM_EXPIRED',
  'EXAM_CANCELLED',
] as const;
export type SessionState = (typeof SESSION_STATES)[number];

export const TERMINAL_STATES: readonly SessionState[] = [
  'SUBMITTED',
  'AUTO_SUBMITTED',
  'AUTO_FINALIZED',
  'EXAM_EXPIRED',
  'EXAM_CANCELLED',
];

/** States in which the student has received the paper and the clock is running. */
export const STARTED_STATES: readonly SessionState[] = [
  'EXAM_ACTIVE',
  'TEMPORARILY_DISCONNECTED',
  'EXAM_SUSPENDED',
  'RECOVERY_PENDING',
  'SUBMISSION_PENDING',
];

export const EXAM_STATUSES = ['DRAFT', 'PUBLISHED', 'ACTIVE', 'PAUSED', 'ENDED', 'CANCELLED'] as const;
export type ExamStatus = (typeof EXAM_STATUSES)[number];

export const CAPABILITY_STATUSES = [
  'SUPPORTED_ACTIVE',
  'PERMISSION_UNAVAILABLE',
  'UNSUPPORTED',
  'UNABLE_TO_VERIFY',
  'POTENTIAL_VIOLATION',
  'CONFIRMED_CONDITION',
] as const;
export type CapabilityStatus = (typeof CAPABILITY_STATUSES)[number];

export const CONFIDENCES = ['LOW', 'MEDIUM', 'HIGH', 'CONFIRMED'] as const;
export type Confidence = (typeof CONFIDENCES)[number];

export const SEVERITIES = ['INFORMATIONAL', 'LOW', 'MEDIUM', 'HIGH'] as const;
export type Severity = (typeof SEVERITIES)[number];

export const ENFORCEMENT_ACTIONS = [
  'NONE',
  'MONITOR_ONLY',
  'WARN_CONTINUE',
  'WARN_SUSPEND',
  'SUSPEND_PENDING_REVIEW',
  'AUTO_FINALIZE',
] as const;
export type EnforcementAction = (typeof ENFORCEMENT_ACTIONS)[number];

/** Event categories a client is allowed to report. */
export const CLIENT_EVENT_CATEGORIES = [
  'EXAM_FOCUS_LOST',
  'EXAM_FOCUS_RESTORED',
  'APPLICATION_SWITCH_CONFIRMED',
  'EXTERNAL_PASTE_BLOCKED',
  'UNUSUAL_CODE_INSERTION',
  'REMOTE_ACCESS_INDICATOR',
  'VIRTUALIZATION_INDICATOR',
  'PROHIBITED_APPLICATION_INDICATOR',
  'DISPLAY_CONFIGURATION_CHANGED',
  'SCREEN_LOCKED',
  'SYSTEM_SLEEP',
  'SYSTEM_RESUME',
  'NETWORK_RESTORED',
  'APPLICATION_CRASHED',
  'CLOCK_SKEW_DETECTED',
] as const;
export type ClientEventCategory = (typeof CLIENT_EVENT_CATEGORIES)[number];

export type ServerEventCategory =
  | 'HEARTBEAT_MISSING'
  | 'NETWORK_DISCONNECTED'
  | 'SESSION_RECOVERY_REQUESTED'
  | 'DUPLICATE_SESSION_ATTEMPT'
  | 'UNAUTHORIZED_API_REQUEST'
  | 'CLIENT_VERSION_REJECTED'
  | 'OFFLINE_REVISIONS_SYNCED'
  | 'EMERGENCY_EXIT'
  | 'SESSION_SUSPENDED'
  | 'EXAM_AUTO_FINALIZED';
export type EventCategory = ClientEventCategory | ServerEventCategory;

export type Platform = 'windows' | 'macos' | 'linux';
export type Role = 'system_admin' | 'instructor' | 'invigilator' | 'teaching_assistant' | 'student';

export type CompileOutcome =
  | 'SUCCESS'
  | 'SUCCESS_WITH_WARNINGS'
  | 'ERROR'
  | 'TIMEOUT'
  | 'UNAVAILABLE'
  | 'NOT_COMPILED';

export type RunOutcome =
  | 'SUCCESS'
  | 'RUNTIME_ERROR'
  | 'SEGMENTATION_FAULT'
  | 'TIME_LIMIT_EXCEEDED'
  | 'MEMORY_LIMIT_EXCEEDED'
  | 'OUTPUT_LIMIT_EXCEEDED'
  | 'SERVICE_UNAVAILABLE'
  | 'CANCELLED'
  | 'NOT_RUN';

export type JobStatus = 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
export type JobKind = 'COMPILE' | 'RUN' | 'SAMPLE_TESTS' | 'EVALUATE';

/** Client-side preflight check keys, in display order. */
export const CLIENT_CHECK_KEYS = [
  'operating_system',
  'server_connectivity',
  'clock_sync',
  'kiosk_mode',
  'focus_monitoring',
  'foreground_detection',
  'paste_guard',
  'content_protection',
  'virtual_machine',
  'remote_access',
  'prohibited_apps',
  'display_configuration',
  'recovery_storage',
  'disk_space',
  'accessibility',
] as const;
export type ClientCheckKey = (typeof CLIENT_CHECK_KEYS)[number];

// ----- envelopes -----------------------------------------------------------

export interface ApiSuccess<T> {
  data: T;
  meta?: Record<string, unknown>;
}

export interface ApiErrorBody {
  error: { code: string; message: string; details: unknown; request_id: string | null };
}

export interface PageMeta {
  page: number;
  page_size: number;
  total: number;
}

// ----- identity ------------------------------------------------------------

export interface StudentProfile {
  roll_number: string;
  registration_number: string | null;
  department: string | null;
  semester: string | null;
  section: string | null;
}

export interface UserInfo {
  id: string;
  email: string;
  full_name: string;
  roles: Role[];
  is_active: boolean;
  auth_provider: string;
  must_change_password: boolean;
  last_login_at: string | null;
  profile: StudentProfile | null;
}

export interface TokenBundle {
  access_token: string;
  token_type: 'Bearer';
  expires_in: number;
  access_expires_at: string;
  refresh_token: string;
  user: UserInfo;
}

export interface AuthConfig {
  institution: string;
  /** Set by the institution's administrator; empty when not provided. */
  support_contact?: string;
  contest_procedure?: string;
  privacy_notice_url?: string;
  oidc_enabled: boolean;
  oidc_provider_name: string;
  credential_login_enabled: boolean;
  min_client_version: string;
}

// ----- student session -----------------------------------------------------

export interface Limits {
  compile_timeout_ms: number;
  compile_memory_kb: number;
  cpu_time_ms: number;
  wall_time_ms: number;
  memory_kb: number;
  max_source_bytes: number;
  max_stdin_bytes: number;
  max_output_bytes: number;
  max_processes: number;
  max_file_kb: number;
}

/** The part of the examination policy the desktop client needs. */
export interface ClientPolicy {
  preset: string;
  autosave_local_ms: number;
  autosave_sync_ms: number;
  heartbeat_interval_s: number;
  connectivity_mode: 'STRICT' | 'LIMITED_OFFLINE';
  offline_grace_seconds: number;
  allow_internal_clipboard: boolean;
  allow_code_completion: boolean;
  allow_question_submit: boolean;
  record_foreground_process: boolean;
  content_protection: boolean;
  max_displays: number;
  focus_confirm_ms: number;
  large_insert_threshold: number;
  prohibited_categories: string[];
  limits: Limits;
  accessibility: Record<string, unknown>;
}

export interface ClockView {
  server_time: string;
  state: SessionState;
  exam_status: ExamStatus;
  deadline_at: string | null;
  remaining_seconds: number | null;
  reason: string;
}

export interface SessionView extends ClockView {
  session_id: string;
  session_code: string;
  institution: string;
  examination: {
    id: string;
    name: string;
    status: ExamStatus;
    duration_minutes: number;
    compiler_standard: 'c99' | 'c11' | 'c17';
    is_mock: boolean;
    scheduled_start: string | null;
  };
  student: {
    name: string;
    email: string;
    roll_number: string;
    group: string;
    section: string;
    department: string;
  };
  policy: ClientPolicy;
  policy_acknowledged: boolean;
  preflight_passed: boolean;
  question_status: Record<string, QuestionProgress>;
}

export type QuestionProgress = 'NOT_STARTED' | 'IN_PROGRESS' | 'SUBMITTED';

export interface SampleCase {
  id: string;
  stdin: string;
  expected_stdout: string;
  explanation: string;
}

export interface PaperQuestion {
  id: string;
  label: string;
  position: number;
  title: string;
  body: string;
  input_format: string;
  output_format: string;
  constraints: string;
  marks: number;
  starter_code: string;
  limits: { cpu_time_ms: number; memory_kb: number; max_source_bytes: number };
  samples: SampleCase[];
  status: QuestionProgress;
}

export interface PreflightReportItem {
  key: ClientCheckKey;
  status: CapabilityStatus;
  detail: string;
  data: Record<string, unknown>;
}

export type PreflightOutcome = 'PASS' | 'WARN' | 'FAIL' | 'UNVERIFIED' | 'WAIVED';

export interface PreflightCheckResult {
  key: string;
  title: string;
  explanation: string;
  remediation: string;
  status: CapabilityStatus;
  outcome: PreflightOutcome;
  mandatory: boolean;
  detail: string;
  source: 'client' | 'server';
}

export interface PreflightResult {
  passed: boolean;
  state: SessionState;
  checks: PreflightCheckResult[];
  evaluated_at: string;
}

export interface RevisionUpload {
  question_id: string;
  revision_no: number;
  source: string;
  sha256: string;
  client_created_at?: string;
  origin?: 'ONLINE' | 'OFFLINE_BUFFERED';
}

export type RevisionAckStatus = 'STORED' | 'DUPLICATE' | 'UNCHANGED' | 'QUARANTINED' | 'REJECTED';

export interface RevisionAck {
  question_id: string;
  revision_no: number;
  status: RevisionAckStatus;
  reason?: string;
  sha256?: string;
  revision_id?: string;
  verified?: boolean;
  latest_revision_no?: number;
}

export interface StoredRevision {
  id: string;
  question_id: string;
  revision_no: number;
  sha256: string;
  size_bytes: number;
  origin: string;
  verified: boolean;
  quarantined: boolean;
  client_created_at: string | null;
  server_received_at: string;
  source?: string;
}

export interface RunResultView {
  position: number;
  outcome: RunOutcome;
  exit_code: number | null;
  signal: number | null;
  stdout: string;
  stderr: string;
  cpu_time_ms: number | null;
  wall_time_ms: number | null;
  memory_kb: number | null;
  output_truncated: boolean;
  test_case_id?: string;
  passed?: boolean | null;
  stdin?: string;
  expected_stdout?: string;
}

export interface JobView {
  job_id: string;
  kind: JobKind;
  status: JobStatus;
  question_id: string;
  queue_position: number | null;
  created_at: string;
  finished_at: string | null;
  compile: { outcome: CompileOutcome; diagnostics: string; warning_count: number };
  results: RunResultView[];
  error: string;
}

export interface SecurityEventReport {
  client_event_id: string;
  category: ClientEventCategory;
  occurred_at: string;
  confidence: Confidence;
  detection_source: string;
  capability_status?: CapabilityStatus;
  question_id?: string;
  details: Record<string, string | number | boolean | null | string[]>;
}

export interface EventOutcome {
  event_id: string;
  duplicate: boolean;
  action: EnforcementAction;
  message: string;
  category: string;
}

export interface EventsResponse {
  state: SessionState;
  results: EventOutcome[];
  reason: string;
}

export interface Receipt {
  submission_id: string;
  receipt_code: string;
  examination: { id: string; name: string };
  session_code: string;
  student: { name: string; roll_number: string; email: string; group: string; section: string };
  submitted_at: string;
  submission_type: 'MANUAL' | 'AUTO_DEADLINE' | 'POLICY_FINALIZED' | 'STAFF_FINALIZED' | 'TECHNICAL_RECOVERY';
  status: SessionState;
  finalization_reason: string | null;
  supersedes_id: string | null;
  questions: {
    label: string;
    title: string;
    filename: string;
    sha256: string;
    size_bytes: number;
    answered: boolean;
  }[];
}

export interface AnnouncementView {
  id: string;
  kind: 'ANNOUNCEMENT' | 'WARNING' | 'MESSAGE';
  body: string;
  created_at: string;
}

// ----- WebSocket messages --------------------------------------------------

export type SessionSocketMessage =
  | ({ type: 'ready' } & ClockView)
  | { type: 'session_state'; state: SessionState | 'REFRESH'; reason: string }
  | { type: 'exam_state'; status: ExamStatus }
  | { type: 'deadline'; deadline_at: string | null; server_time: string }
  | ({ type: 'announcement' } & AnnouncementView)
  | { type: 'enforcement'; action: EnforcementAction; message: string; category: string; state: SessionState }
  | { type: 'job'; job_id: string; status: JobStatus }
  | { type: 'assistance'; id: string; status: string; response: string }
  | { type: 'pong'; server_time: string };

// ----- staff: monitoring ---------------------------------------------------

export interface MonitorRow {
  id: string | null;
  session_code: string;
  user_id: string;
  name: string;
  roll_number: string;
  group: string;
  group_id: string | null;
  platform: string;
  os_version?: string;
  app_version?: string;
  state: SessionState | 'NOT_JOINED';
  connection_status: 'UNKNOWN' | 'ONLINE' | 'WARNING' | 'DISCONNECTED';
  last_heartbeat_at?: string | null;
  last_interaction_at?: string | null;
  last_code_change_at?: string | null;
  last_autosave_at?: string | null;
  unsynced_revisions?: number;
  current_question_id?: string | null;
  started_at?: string | null;
  deadline_at?: string | null;
  ended_at?: string | null;
  active_edit_seconds?: number;
  compile_count: number;
  compile_error_count?: number;
  run_success_count?: number;
  paste_block_count?: number;
  focus_loss_count?: number;
  alert_count: number;
  open_incident_count: number;
  submission_status: 'NONE' | 'PENDING' | 'SUBMITTED' | 'AUTO_SUBMITTED' | 'AUTO_FINALIZED';
  reason?: string;
}

export interface OverviewCounts {
  registered: number;
  joined: number;
  not_joined: number;
  in_preflight: number;
  waiting_room: number;
  writing: number;
  inactive: number;
  disconnected: number;
  suspended: number;
  recovery_pending: number;
  pending_incidents: number;
  submitted: number;
  auto_submitted: number;
  auto_finalized: number;
  expired: number;
}

export type MonitorSocketMessage =
  | { type: 'snapshot'; exam_status: ExamStatus; items: MonitorRow[]; counts: OverviewCounts; server_time: string }
  | { type: 'sessions'; items: MonitorRow[] }
  | { type: 'overview'; counts: OverviewCounts; server_time: string }
  | { type: 'exam'; status: ExamStatus }
  | {
      type: 'alert';
      session_id: string;
      group_id: string | null;
      incident_id: string | null;
      category: EventCategory;
      severity: Severity;
      confidence: Confidence;
      action: EnforcementAction;
    }
  | { type: 'incident'; incident_id: string; status: string; group_id: string | null }
  | { type: 'assistance'; id: string; status: string; session_id?: string; group_id?: string | null; message?: string }
  | { type: 'pong'; server_time: string };

// ----- helpers -------------------------------------------------------------

export function isKnown<T extends string>(values: readonly T[], value: unknown): value is T {
  return typeof value === 'string' && (values as readonly string[]).includes(value);
}

export function isTerminal(state: string): boolean {
  return (TERMINAL_STATES as readonly string[]).includes(state);
}

export function isStarted(state: string): boolean {
  return (STARTED_STATES as readonly string[]).includes(state);
}
