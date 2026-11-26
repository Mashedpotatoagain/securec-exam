/**
 * Shapes returned by the staff-facing API that the desktop client does not
 * need, and so are not in `@securec/shared-types`.
 *
 * They mirror `services/backend/app/api/v1/*.py`. Enumerated fields are typed
 * as `string` where the server may add values, so unknown values still render.
 */
import type { ExamStatus, MonitorRow, Role, UserInfo } from '@securec/shared-types';

export type QuestionMode = 'COMMON' | 'MULTIPLE_SETS' | 'GROUP_SETS' | 'RANDOM_POOL' | 'INDIVIDUAL';
export const QUESTION_MODES: readonly QuestionMode[] = ['COMMON', 'MULTIPLE_SETS', 'GROUP_SETS', 'RANDOM_POOL', 'INDIVIDUAL'];

export type CompilerStandard = 'c99' | 'c11' | 'c17';
export const COMPILER_STANDARDS: readonly CompilerStandard[] = ['c99', 'c11', 'c17'];

export type PolicyPreset = 'MONITOR' | 'STANDARD' | 'STRICT' | 'CUSTOM';

export interface CourseRef {
  id: string;
  code: string;
  name: string;
}

export interface Exam {
  id: string;
  name: string;
  course: CourseRef | null;
  semester: string | null;
  status: ExamStatus;
  scheduled_start: string | null;
  scheduled_end: string | null;
  duration_minutes: number;
  actual_start_at: string | null;
  actual_end_at: string | null;
  paused_at: string | null;
  total_paused_seconds: number;
  max_marks: number;
  compiler_standard: CompilerStandard;
  question_mode: QuestionMode;
  shuffle_questions: boolean;
  pool_draw_count: number | null;
  is_mock: boolean;
  late_entry_minutes: number | null;
  min_client_version: string | null;
  created_at: string | null;
  capabilities: string[];
  assigned_group_id: string | null;
  access_code?: string | null;
  access_code_expires_at?: string | null;
}

export interface ExamDetail extends Exam {
  policy?: Policy | null;
  question_count: number;
  candidate_count: number;
}

export interface ExamCreateInput {
  course_id: string;
  name: string;
  semester?: string | null;
  scheduled_start?: string | null;
  scheduled_end?: string | null;
  duration_minutes: number;
  compiler_standard: CompilerStandard;
  question_mode: QuestionMode;
  shuffle_questions: boolean;
  pool_draw_count?: number | null;
  is_mock: boolean;
  late_entry_minutes?: number | null;
  max_marks?: number;
  policy_preset: Exclude<PolicyPreset, 'CUSTOM'>;
}

export type ExamPatchInput = Partial<Omit<ExamCreateInput, 'course_id' | 'policy_preset'>> & {
  min_client_version?: string | null;
};

export interface Policy {
  preset: string;
  enforcement: Record<string, string>;
  warn_limit: number;
  autosave_local_ms: number;
  autosave_sync_ms: number;
  heartbeat_interval_s: number;
  heartbeat_warning_s: number;
  heartbeat_disconnect_s: number;
  connectivity_mode: 'STRICT' | 'LIMITED_OFFLINE';
  offline_grace_seconds: number;
  allow_internal_clipboard: boolean;
  allow_code_completion: boolean;
  allow_question_submit: boolean;
  allow_self_resume_same_device: boolean;
  record_foreground_process: boolean;
  content_protection: boolean;
  max_displays: number;
  focus_confirm_ms: number;
  large_insert_threshold: number;
  compile_rate_per_minute: number;
  mandatory_checks: string[];
  verified_checks: string[];
  prohibited_categories: string[];
  limits: Record<string, number>;
  accessibility: Record<string, unknown>;
  submission_retention_days: number | null;
  incident_retention_days: number | null;
}

export interface PolicyBundle {
  policy: Policy;
  configurable_categories: string[];
  presets: Record<string, Record<string, string>>;
  default_limits: Record<string, number>;
  limit_ceilings: Record<string, number>;
  client_checks: string[];
  server_checks: string[];
}

export type TestCaseKind = 'SAMPLE' | 'HIDDEN';
export type MatchMode = 'EXACT' | 'WHITESPACE_NORMALIZED';

export interface TestCase {
  id: string;
  position: number;
  kind: TestCaseKind;
  stdin_text: string;
  expected_stdout: string;
  match_mode: MatchMode;
  cpu_time_ms: number | null;
  memory_kb: number | null;
  weight: number;
  explanation: string;
}

export interface TestCaseInput {
  kind: TestCaseKind;
  stdin_text: string;
  expected_stdout: string;
  match_mode: MatchMode;
  cpu_time_ms: number | null;
  memory_kb: number | null;
  weight: number;
  explanation: string;
  position?: number | null;
}

export interface Question {
  id: string;
  exam_id: string;
  position: number;
  title: string;
  body: string;
  input_format: string;
  output_format: string;
  constraints_text: string;
  marks: number;
  starter_code: string;
  set_label: string | null;
  group_id: string | null;
  in_pool: boolean;
  limits: Record<string, number> | null;
  test_cases: TestCase[];
  hidden_case_count: number;
}

export interface QuestionInput {
  title: string;
  body: string;
  input_format: string;
  output_format: string;
  constraints_text: string;
  marks: number;
  starter_code: string;
  set_label: string | null;
  group_id: string | null;
  in_pool: boolean;
  position?: number | null;
  limits?: Record<string, number> | null;
}

export interface AssignmentPreview {
  stored: boolean;
  mode: QuestionMode;
  assigned_set: string | null;
  questions: { id: string; title: string; marks: number; set_label: string | null }[];
}

export interface Group {
  id: string;
  name: string;
  students: number;
}

export interface RosterStudent {
  user_id: string;
  name: string;
  email: string;
  roll_number: string;
  registration_number: string | null;
  department: string | null;
  semester: string | null;
  section: string | null;
  group: string;
  group_id: string | null;
  assigned_set: string | null;
  has_credential: boolean;
  credential_used: boolean;
  accommodations: Record<string, unknown>;
}

export interface RosterPreviewRow {
  line: number;
  roll_number: string;
  name: string;
  email: string;
  group: string;
  section: string;
  department: string;
  semester: string;
  registration_number: string;
  extra_time_minutes: number;
  action: 'create' | 'update' | 'already_enrolled' | string;
  errors: string[];
  warnings: string[];
}

export interface RosterPreview {
  rows: RosterPreviewRow[];
  total: number;
  valid: number;
  invalid: number;
  groups: string[];
  can_import: boolean;
}

export interface RosterImportResult {
  imported: { users_created: number; users_updated: number; candidates_added: number; candidates_updated: number };
  total: number;
  groups: string[];
}

export interface IssuedCredential {
  roll_number: string;
  name: string;
  email: string;
  credential: string;
}

export type StaffDuty = 'CO_INSTRUCTOR' | 'INVIGILATOR' | 'TEACHING_ASSISTANT';

export interface StaffAssignment {
  user_id: string;
  name: string;
  email: string;
  duty: StaffDuty;
  group_id: string | null;
  group: string | null;
  can_authorize_recovery: boolean;
  can_finalize: boolean;
}

export interface StaffAssignInput {
  user_id: string;
  duty: StaffDuty;
  group_id: string | null;
  can_authorize_recovery: boolean;
  can_finalize: boolean;
}

export interface Extension {
  id: string;
  user_id: string;
  name: string;
  roll_number: string;
  minutes: number;
  reason: string;
  granted_by: string;
  created_at: string | null;
}

export interface PreflightWaiver {
  id: string;
  user_id: string;
  /** The student's name and roll number, as the server holds them. */
  name?: string;
  roll_number?: string;
  check_key: string;
  reason: string;
  granted_by: string;
  created_at: string | null;
}

export interface Announcement {
  id: string;
  kind: string;
  body: string;
  sender: string;
  created_at: string | null;
  target_session_id: string | null;
  /** Set when the sender could address only one group. */
  target_group_id?: string | null;
}

export interface AssistanceRequest {
  id: string;
  session_id: string;
  name: string;
  roll_number: string;
  message: string;
  status: 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED' | string;
  created_at: string | null;
  response: string | null;
  handled_at: string | null;
}

export interface AuditEntry {
  id: number;
  occurred_at: string | null;
  actor_id: string | null;
  /** "System" for entries written by the server itself. */
  actor_name?: string;
  actor_email?: string;
  actor_roles: string[] | string | null;
  action: string;
  object_type: string | null;
  object_id: string | null;
  exam_id?: string | null;
  ip_address?: string | null;
  details: unknown;
}

export interface SecurityEvent {
  id: string;
  session_id: string;
  incident_id: string | null;
  category: string;
  origin: string;
  occurred_at: string | null;
  received_at: string | null;
  platform: string | null;
  detection_source: string | null;
  confidence: string;
  severity: string;
  capability_status: string | null;
  policy_action: string | null;
  enforcement_action: string | null;
  question_id: string | null;
  details: unknown;
}

export interface Incident {
  id: string;
  exam_id: string;
  session_id: string;
  user_id: string;
  category: string;
  severity: string;
  confidence: string;
  status: string;
  enforcement_action: string | null;
  event_count: number;
  summary: string | null;
  opened_at: string | null;
  updated_at: string | null;
  closed_at: string | null;
  /** Present in list responses. */
  name?: string;
  roll_number?: string;
  session_code?: string;
}

export interface IncidentReview {
  id: string;
  decision: string;
  notes: string;
  reviewer: string;
  created_at: string | null;
}

export interface IncidentDetail extends Incident {
  student: { name: string; roll_number: string };
  session_code: string;
  session_state: string;
  events: SecurityEvent[];
  reviews: IncidentReview[];
}

export const REVIEW_DECISIONS = ['NOTE', 'NO_ACTION', 'FALSE_POSITIVE', 'WARNING_ISSUED', 'CONFIRMED_VIOLATION', 'ESCALATED'] as const;
export type ReviewDecision = (typeof REVIEW_DECISIONS)[number];

export interface SessionDetail {
  session: MonitorRow | null;
  student: {
    name: string;
    email: string;
    roll_number: string;
    department: string | null;
    semester: string | null;
    section: string | null;
    registration_number: string | null;
  };
  questions: { id: string; label: string; title: string; marks: number }[];
  timeline: { at: string | null; from: string | null; to: string; actor: string; actor_id: string | null; reason: string | null }[];
  connection_history: { at: string | null; status: string }[];
  events: SecurityEvent[];
  incidents: Incident[];
  capabilities: {
    key: string;
    status: string;
    mandatory: boolean;
    passed: boolean | null;
    waived: boolean;
    detail: string | null;
    reported_at: string | null;
  }[];
  compilations: {
    job_id: string;
    kind: string;
    status: string;
    question_id: string;
    compile_outcome: string | null;
    warning_count: number | null;
    created_at: string | null;
  }[];
  submissions: {
    id: string;
    receipt_code: string;
    type: string;
    submitted_at: string | null;
    is_current: boolean;
    termination_reason: string | null;
    supersedes_id: string | null;
  }[];
  can: string[];
}

export interface Revision {
  id: string;
  question_id: string;
  revision_no: number;
  sha256: string;
  size_bytes: number;
  origin: string;
  verified: boolean;
  quarantined: boolean;
  client_created_at: string | null;
  server_received_at: string | null;
  source?: string;
}

export interface SessionCode {
  revisions: Revision[];
  quarantined?: Revision[];
}

export interface SubmissionRow {
  file_id: string;
  submission_id: string;
  session_id: string;
  user_id: string;
  submitted_at: string | null;
  name: string;
  roll_number: string;
  email: string;
  group: string | null;
  section: string | null;
  question: string;
  question_title: string;
  size_bytes: number;
  sha256: string;
  compile_status: string;
  tests_passed: number | null;
  tests_total: number | null;
  submission_type: string;
  is_current: boolean;
  termination_reason: string | null;
  revision_verified: boolean;
  marks_awarded: number | null;
  receipt_code: string;
}

export interface StaffJobView {
  job_id: string;
  kind: string;
  status: string;
  question_id: string;
  created_at: string | null;
  finished_at: string | null;
  source_sha256: string | null;
  compile: { outcome: string | null; diagnostics: string | null; warning_count: number | null };
  results: {
    position: number;
    test_case_id: string | null;
    hidden: boolean;
    outcome: string;
    passed: boolean | null;
    cpu_time_ms: number | null;
    memory_kb: number | null;
  }[];
  error: string | null;
}

export interface SubmissionFile {
  file_id: string;
  submission_id: string;
  student: { name: string; roll_number: string; group: string | null };
  question: string;
  question_title: string;
  filename: string;
  source: string;
  sha256: string;
  size_bytes: number;
  compile_status: string;
  tests_passed: number | null;
  tests_total: number | null;
  revision_verified: boolean;
  marks_awarded: number | null;
  evaluator_notes: string | null;
  submitted_at: string | null;
  submission_type: string;
  termination_reason: string | null;
  evaluation: StaffJobView | null;
  can_evaluate: boolean;
}

/** A matching region: inclusive, one-based `[first line, last line]` in each program. */
export interface SimilarityRegion {
  a: [number, number] | null;
  b: [number, number] | null;
}

export interface SimilarityPair {
  id: string;
  file_a_id: string;
  file_b_id: string;
  roll_a: string;
  roll_b: string;
  score: number;
  regions: SimilarityRegion[];
  reliable: boolean;
}

export interface SimilarityReport {
  id: string;
  question_id: string;
  created_at: string | null;
  params: Record<string, number>;
  submission_count: number;
  pair_count: number;
  notes: string | null;
  pairs?: SimilarityPair[];
}

export interface Course {
  id: string;
  code: string;
  name: string;
  semester: string | null;
  is_archived: boolean;
  instructors: { id: string; name: string; email: string }[];
}

export interface CreatedUser extends UserInfo {
  temporary_password?: string;
}

export interface UserCreateInput {
  email: string;
  full_name: string;
  roles: Role[];
  password?: string | null;
}

export interface InstitutionSetting {
  key: string;
  value: string | number | null;
  description: string;
  overridden: boolean;
}

/** What one retention run removed, per finished examination. The count names are the server's. */
export interface RetentionReport {
  examinations: {
    exam_id: string;
    incident_data?: Record<string, number>;
    submission_data?: Record<string, number>;
  }[];
  /** The periods applied to examinations that do not set their own. */
  defaults?: { submission_retention_days: number; incident_retention_days: number };
}

export interface WorkerStatus {
  worker_id: string;
  sandbox: string | null;
  selftest_passed: boolean | null;
  last_seen_at: string | null;
  alive: boolean;
}

export interface SystemStatus {
  environment: string;
  database: string;
  redis_configured: boolean;
  oidc_enabled: boolean;
  scheduler_enabled: boolean;
  queue_depth: number;
  workers: WorkerStatus[];
  production_problems: string[];
}

export interface Readiness {
  ready: boolean;
  checks: Record<string, string>;
  workers: number;
  server_time: string;
}

export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}
