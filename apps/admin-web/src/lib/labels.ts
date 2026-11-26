/**
 * Display text and tone for the server's enumerations.
 *
 * Every status is shown as words; the tone only adds colour and a small glyph.
 * A value the portal does not know is still shown, in its humanised form.
 */
import { humanise } from './format';

export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';

export interface Described {
  label: string;
  tone: Tone;
}

type Table = Record<string, Described>;

function lookup(table: Table, value: string | null | undefined): Described {
  if (!value) return { label: 'Unknown', tone: 'neutral' };
  return table[value] ?? { label: humanise(value), tone: 'neutral' };
}

const SESSION_STATES: Table = {
  NOT_JOINED: { label: 'Not joined', tone: 'neutral' },
  REGISTERED: { label: 'Registered', tone: 'neutral' },
  AUTHENTICATED: { label: 'Signed in', tone: 'neutral' },
  PREFLIGHT_PENDING: { label: 'Running checks', tone: 'info' },
  PREFLIGHT_FAILED: { label: 'Checks failed', tone: 'danger' },
  WAITING_ROOM: { label: 'Waiting room', tone: 'info' },
  EXAM_ACTIVE: { label: 'Writing', tone: 'success' },
  TEMPORARILY_DISCONNECTED: { label: 'Disconnected', tone: 'warning' },
  EXAM_SUSPENDED: { label: 'Suspended', tone: 'danger' },
  RECOVERY_PENDING: { label: 'Awaiting recovery', tone: 'warning' },
  SUBMISSION_PENDING: { label: 'Submitting', tone: 'info' },
  SUBMITTED: { label: 'Submitted', tone: 'success' },
  AUTO_SUBMITTED: { label: 'Auto-submitted', tone: 'info' },
  AUTO_FINALIZED: { label: 'Auto-finalised', tone: 'warning' },
  EXAM_EXPIRED: { label: 'Expired', tone: 'neutral' },
  EXAM_CANCELLED: { label: 'Cancelled', tone: 'neutral' },
};

const EXAM_STATUSES: Table = {
  DRAFT: { label: 'Draft', tone: 'neutral' },
  PUBLISHED: { label: 'Published', tone: 'info' },
  ACTIVE: { label: 'Running', tone: 'success' },
  PAUSED: { label: 'Paused', tone: 'warning' },
  ENDED: { label: 'Ended', tone: 'neutral' },
  CANCELLED: { label: 'Cancelled', tone: 'danger' },
};

const CONNECTIONS: Table = {
  UNKNOWN: { label: 'Unknown', tone: 'neutral' },
  ONLINE: { label: 'Online', tone: 'success' },
  WARNING: { label: 'Unstable', tone: 'warning' },
  DISCONNECTED: { label: 'Disconnected', tone: 'danger' },
};

const SEVERITIES: Table = {
  INFORMATIONAL: { label: 'Informational', tone: 'neutral' },
  LOW: { label: 'Low', tone: 'info' },
  MEDIUM: { label: 'Medium', tone: 'warning' },
  HIGH: { label: 'High', tone: 'danger' },
};

/** Confidence is how sure the detection is, not how serious it is: it gets no alarm colours. */
const CONFIDENCES: Table = {
  LOW: { label: 'Low', tone: 'neutral' },
  MEDIUM: { label: 'Medium', tone: 'neutral' },
  HIGH: { label: 'High', tone: 'info' },
  CONFIRMED: { label: 'Confirmed', tone: 'info' },
};

const INCIDENT_STATUSES: Table = {
  OPEN: { label: 'Open', tone: 'warning' },
  UNDER_REVIEW: { label: 'Under review', tone: 'info' },
  ESCALATED: { label: 'Escalated', tone: 'danger' },
  DISMISSED: { label: 'Dismissed', tone: 'neutral' },
  CONFIRMED: { label: 'Confirmed', tone: 'danger' },
  RESOLVED: { label: 'Resolved', tone: 'success' },
};

const ACTIONS: Table = {
  NONE: { label: 'None', tone: 'neutral' },
  MONITOR_ONLY: { label: 'Record only', tone: 'neutral' },
  WARN_CONTINUE: { label: 'Warn and continue', tone: 'info' },
  WARN_SUSPEND: { label: 'Warn, then suspend', tone: 'warning' },
  SUSPEND_PENDING_REVIEW: { label: 'Suspend for review', tone: 'danger' },
  AUTO_FINALIZE: { label: 'Finalise automatically', tone: 'danger' },
};

const SUBMISSION_STATUSES: Table = {
  NONE: { label: 'Not submitted', tone: 'neutral' },
  PENDING: { label: 'Submitting', tone: 'info' },
  SUBMITTED: { label: 'Submitted', tone: 'success' },
  AUTO_SUBMITTED: { label: 'Auto-submitted', tone: 'info' },
  AUTO_FINALIZED: { label: 'Auto-finalised', tone: 'warning' },
};

const SUBMISSION_TYPES: Table = {
  MANUAL: { label: 'Submitted by student', tone: 'success' },
  AUTO_DEADLINE: { label: 'Auto-submitted at deadline', tone: 'info' },
  POLICY_FINALIZED: { label: 'Finalised by policy', tone: 'warning' },
  STAFF_FINALIZED: { label: 'Finalised by staff', tone: 'warning' },
  TECHNICAL_RECOVERY: { label: 'Recovery submission', tone: 'info' },
};

const COMPILE_OUTCOMES: Table = {
  SUCCESS: { label: 'Compiles', tone: 'success' },
  SUCCESS_WITH_WARNINGS: { label: 'Compiles with warnings', tone: 'warning' },
  ERROR: { label: 'Compile error', tone: 'danger' },
  TIMEOUT: { label: 'Compile timed out', tone: 'danger' },
  UNAVAILABLE: { label: 'Compiler unavailable', tone: 'neutral' },
  NOT_COMPILED: { label: 'Not compiled', tone: 'neutral' },
};

const CAPABILITY_STATUSES: Table = {
  SUPPORTED_ACTIVE: { label: 'Active', tone: 'success' },
  PERMISSION_UNAVAILABLE: { label: 'Permission unavailable', tone: 'warning' },
  UNSUPPORTED: { label: 'Unsupported', tone: 'warning' },
  UNABLE_TO_VERIFY: { label: 'Unable to verify', tone: 'warning' },
  POTENTIAL_VIOLATION: { label: 'Potential violation', tone: 'danger' },
  CONFIRMED_CONDITION: { label: 'Confirmed condition', tone: 'danger' },
};

const ROLES: Record<string, string> = {
  system_admin: 'System administrator',
  instructor: 'Instructor',
  invigilator: 'Invigilator',
  teaching_assistant: 'Teaching assistant',
  student: 'Student',
};

const DUTIES: Record<string, string> = {
  CO_INSTRUCTOR: 'Co-instructor',
  INVIGILATOR: 'Invigilator',
  TEACHING_ASSISTANT: 'Teaching assistant',
};

const QUESTION_MODES: Record<string, string> = {
  COMMON: 'Same questions for everyone',
  MULTIPLE_SETS: 'Multiple sets',
  GROUP_SETS: 'One set per group',
  RANDOM_POOL: 'Random draw from a pool',
  INDIVIDUAL: 'Assigned individually',
};

const REVIEW_DECISIONS: Record<string, string> = {
  NOTE: 'Note only',
  NO_ACTION: 'No action needed',
  FALSE_POSITIVE: 'False positive',
  WARNING_ISSUED: 'Warning issued',
  CONFIRMED_VIOLATION: 'Confirmed violation',
  ESCALATED: 'Escalated',
  CONTESTED_BY_STUDENT: 'Contested by student',
};

export const describeSessionState = (value: string | null | undefined) => lookup(SESSION_STATES, value);
export const describeExamStatus = (value: string | null | undefined) => lookup(EXAM_STATUSES, value);
export const describeConnection = (value: string | null | undefined) => lookup(CONNECTIONS, value);
export const describeSeverity = (value: string | null | undefined) => lookup(SEVERITIES, value);
export const describeConfidence = (value: string | null | undefined) => lookup(CONFIDENCES, value);
export const describeIncidentStatus = (value: string | null | undefined) => lookup(INCIDENT_STATUSES, value);
export const describeAction = (value: string | null | undefined) => lookup(ACTIONS, value);
export const describeSubmissionStatus = (value: string | null | undefined) => lookup(SUBMISSION_STATUSES, value);
export const describeSubmissionType = (value: string | null | undefined) => lookup(SUBMISSION_TYPES, value);
export const describeCompile = (value: string | null | undefined) => lookup(COMPILE_OUTCOMES, value);
export const describeCapabilityStatus = (value: string | null | undefined) => lookup(CAPABILITY_STATUSES, value);

export const roleLabel = (value: string) => ROLES[value] ?? humanise(value);
export const dutyLabel = (value: string) => DUTIES[value] ?? humanise(value);
export const questionModeLabel = (value: string) => QUESTION_MODES[value] ?? humanise(value);
export const reviewDecisionLabel = (value: string) => REVIEW_DECISIONS[value] ?? humanise(value);
export const categoryLabel = (value: string | null | undefined) => humanise(value);

export const SESSION_STATE_OPTIONS = Object.keys(SESSION_STATES);
export const INCIDENT_STATUS_OPTIONS = Object.keys(INCIDENT_STATUSES);
export const SEVERITY_OPTIONS = Object.keys(SEVERITIES);
export const ENFORCEMENT_OPTIONS = ['MONITOR_ONLY', 'WARN_CONTINUE', 'WARN_SUSPEND', 'SUSPEND_PENDING_REVIEW', 'AUTO_FINALIZE'];

/**
 * Advisory categories: recorded for reviewers, never enforced. The server
 * accepts only "Record only" for them and rejects a policy that says otherwise
 * (ADVISORY_ONLY in the backend's policy service; keep the two lists the same).
 */
export const ADVISORY_ONLY_CATEGORIES: readonly string[] = [
  'UNUSUAL_CODE_INSERTION',
  'HEARTBEAT_MISSING',
  'NETWORK_DISCONNECTED',
  'NETWORK_RESTORED',
  'CLOCK_SKEW_DETECTED',
  'OFFLINE_REVISIONS_SYNCED',
  'EXAM_FOCUS_RESTORED',
  'SYSTEM_RESUME',
  'APPLICATION_CRASHED',
];

export const isAdvisoryCategory = (category: string) => ADVISORY_ONLY_CATEGORIES.includes(category);

/** The enforcement actions the server accepts for a category. */
export function enforcementOptionsFor(category: string): readonly string[] {
  return isAdvisoryCategory(category) ? ['MONITOR_ONLY'] : ENFORCEMENT_OPTIONS;
}
export const COMPILE_OPTIONS = Object.keys(COMPILE_OUTCOMES);
export const SUBMISSION_TYPE_OPTIONS = Object.keys(SUBMISSION_TYPES);
export const STAFF_ROLE_OPTIONS = ['system_admin', 'instructor', 'invigilator', 'teaching_assistant'] as const;
