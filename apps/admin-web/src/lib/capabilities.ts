/**
 * What the signed-in staff member may see and do on an examination.
 *
 * The server sends a `capabilities` array with every examination and enforces
 * it on every request. This module only decides what to show: a control whose
 * capability is missing is not rendered at all.
 */
import type { ExamStatus } from '@securec/shared-types';

export const CAPABILITIES = [
  'MANAGE_EXAM',
  'VIEW_QUESTIONS',
  'MONITOR',
  'VIEW_CODE',
  'REVIEW_INCIDENTS',
  'ANNOUNCE',
  'SUSPEND',
  'AUTHORIZE_RECOVERY',
  'FINALIZE',
  'REINSTATE',
  'VIEW_SUBMISSIONS',
  'EVALUATE',
  'EXPORT_SUBMISSIONS',
  'EXPORT_INCIDENTS',
  'VIEW_AUDIT',
] as const;
export type Capability = (typeof CAPABILITIES)[number];

export type CapabilityList = readonly string[] | null | undefined;

export function can(capabilities: CapabilityList, capability: Capability): boolean {
  return Boolean(capabilities?.includes(capability));
}

export function canAny(capabilities: CapabilityList, ...wanted: Capability[]): boolean {
  return wanted.some((capability) => can(capabilities, capability));
}

// ----- examination tabs -----------------------------------------------------

export interface ExamTab {
  /** Path segment under /exams/:examId. */
  path: string;
  label: string;
  /** Shown when the caller holds any of these. An empty list means everyone with access. */
  anyOf: readonly Capability[];
}

export const EXAM_TABS: readonly ExamTab[] = [
  { path: 'setup', label: 'Setup', anyOf: ['MANAGE_EXAM', 'MONITOR'] },
  { path: 'questions', label: 'Questions', anyOf: ['MANAGE_EXAM', 'VIEW_QUESTIONS'] },
  { path: 'roster', label: 'Roster', anyOf: ['MANAGE_EXAM', 'MONITOR', 'VIEW_SUBMISSIONS'] },
  { path: 'staff', label: 'Staff', anyOf: ['MANAGE_EXAM'] },
  { path: 'policy', label: 'Policy', anyOf: ['MANAGE_EXAM', 'MONITOR'] },
  { path: 'monitor', label: 'Monitor', anyOf: ['MONITOR'] },
  { path: 'incidents', label: 'Incidents', anyOf: ['REVIEW_INCIDENTS'] },
  { path: 'submissions', label: 'Submissions', anyOf: ['VIEW_SUBMISSIONS'] },
  { path: 'similarity', label: 'Similarity', anyOf: ['MANAGE_EXAM'] },
  { path: 'extensions', label: 'Extensions and exceptions', anyOf: ['MANAGE_EXAM', 'MONITOR'] },
  { path: 'audit', label: 'Audit', anyOf: ['VIEW_AUDIT'] },
];

export function visibleTabs(capabilities: CapabilityList): ExamTab[] {
  return EXAM_TABS.filter((tab) => tab.anyOf.length === 0 || canAny(capabilities, ...tab.anyOf));
}

export function isTabVisible(capabilities: CapabilityList, path: string): boolean {
  return visibleTabs(capabilities).some((tab) => tab.path === path);
}

/**
 * Where to land when an examination is opened: the tab that matches the
 * caller's job. Managers start at setup, invigilators at the live monitor,
 * teaching assistants at the submissions.
 */
export function defaultTab(capabilities: CapabilityList): string | null {
  const tabs = visibleTabs(capabilities);
  if (tabs.length === 0) return null;
  const preferred = can(capabilities, 'MANAGE_EXAM') ? 'setup' : can(capabilities, 'MONITOR') ? 'monitor' : 'submissions';
  return (tabs.find((tab) => tab.path === preferred) ?? tabs[0]!).path;
}

// ----- examination lifecycle ------------------------------------------------

export type LifecycleAction = 'publish' | 'start' | 'pause' | 'resume' | 'end' | 'cancel';

const LIFECYCLE_BY_STATUS: Record<ExamStatus, readonly LifecycleAction[]> = {
  DRAFT: ['publish', 'cancel'],
  PUBLISHED: ['start', 'cancel'],
  ACTIVE: ['pause', 'end', 'cancel'],
  PAUSED: ['resume', 'end', 'cancel'],
  ENDED: [],
  CANCELLED: [],
};

export function lifecycleActions(capabilities: CapabilityList, status: ExamStatus | string): LifecycleAction[] {
  if (!can(capabilities, 'MANAGE_EXAM')) return [];
  return [...(LIFECYCLE_BY_STATUS[status as ExamStatus] ?? [])];
}

// ----- actions on one student's session -------------------------------------

export type SessionAction =
  | 'message'
  | 'warn'
  | 'suspend'
  | 'resume'
  | 'approveRecovery'
  | 'admit'
  | 'finalize'
  | 'reinstate'
  | 'recoverySubmission'
  | 'viewCode';

/** Whether the API demands a reason, and its shortest acceptable length. */
export const SESSION_ACTION_REASON: Record<SessionAction, { required: boolean; minLength: number }> = {
  message: { required: true, minLength: 1 },
  warn: { required: true, minLength: 1 },
  suspend: { required: true, minLength: 3 },
  resume: { required: false, minLength: 0 },
  approveRecovery: { required: false, minLength: 0 },
  admit: { required: true, minLength: 3 },
  finalize: { required: true, minLength: 3 },
  reinstate: { required: true, minLength: 3 },
  recoverySubmission: { required: true, minLength: 3 },
  viewCode: { required: false, minLength: 0 },
};

const SUSPENDABLE = ['EXAM_ACTIVE', 'TEMPORARILY_DISCONNECTED', 'RECOVERY_PENDING'];
const FINALIZABLE = ['EXAM_ACTIVE', 'TEMPORARILY_DISCONNECTED', 'EXAM_SUSPENDED', 'RECOVERY_PENDING'];
const REINSTATABLE = ['SUBMITTED', 'AUTO_SUBMITTED', 'AUTO_FINALIZED'];
const FINISHED = ['SUBMITTED', 'AUTO_SUBMITTED', 'AUTO_FINALIZED', 'EXAM_EXPIRED', 'EXAM_CANCELLED'];

export interface SessionContext {
  /** The session state. A student without a session has no actions at all. */
  state: string | null | undefined;
  examStatus: ExamStatus | string | null | undefined;
}

/**
 * The actions to offer for one session: the caller must hold the capability
 * and the session must be in a state from which the server accepts the action.
 */
export function sessionActions(capabilities: CapabilityList, context: SessionContext): SessionAction[] {
  const { state, examStatus } = context;
  if (!state || state === 'NOT_JOINED') return [];
  const actions: SessionAction[] = [];
  const running = examStatus === 'ACTIVE' || examStatus === 'PAUSED';

  if (can(capabilities, 'ANNOUNCE') && !FINISHED.includes(state)) actions.push('message', 'warn');
  if (can(capabilities, 'SUSPEND')) {
    if (SUSPENDABLE.includes(state)) actions.push('suspend');
    if (state === 'EXAM_SUSPENDED') actions.push('resume');
  }
  if (can(capabilities, 'AUTHORIZE_RECOVERY')) {
    if (state === 'RECOVERY_PENDING') actions.push('approveRecovery');
    if (state === 'WAITING_ROOM' && examStatus === 'ACTIVE') actions.push('admit');
  }
  if (can(capabilities, 'FINALIZE') && FINALIZABLE.includes(state)) actions.push('finalize');
  if (can(capabilities, 'REINSTATE')) {
    if (REINSTATABLE.includes(state) && running) actions.push('reinstate');
    if (FINISHED.includes(state)) actions.push('recoverySubmission');
  }
  if (can(capabilities, 'VIEW_CODE')) actions.push('viewCode');
  return actions;
}

// ----- portal sections ------------------------------------------------------

export function isSystemAdmin(roles: readonly string[] | null | undefined): boolean {
  return Boolean(roles?.includes('system_admin'));
}

/** Instructors and administrators may create examinations. */
export function canCreateExams(roles: readonly string[] | null | undefined): boolean {
  return Boolean(roles?.some((role) => role === 'system_admin' || role === 'instructor'));
}

export function isStaff(roles: readonly string[] | null | undefined): boolean {
  return Boolean(roles?.some((role) => role !== 'student'));
}
