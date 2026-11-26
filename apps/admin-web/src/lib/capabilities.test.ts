import { describe, expect, it } from 'vitest';
import {
  can,
  canAny,
  canCreateExams,
  CAPABILITIES,
  defaultTab,
  isStaff,
  isSystemAdmin,
  isTabVisible,
  lifecycleActions,
  SESSION_ACTION_REASON,
  sessionActions,
  visibleTabs,
} from './capabilities';

/** The capability sets the server grants (services/backend/app/security/permissions.py). */
const INSTRUCTOR = [...CAPABILITIES];
const INVIGILATOR = ['MONITOR', 'VIEW_CODE', 'REVIEW_INCIDENTS', 'ANNOUNCE', 'SUSPEND'];
const INVIGILATOR_WITH_RECOVERY = [...INVIGILATOR, 'AUTHORIZE_RECOVERY'];
const INVIGILATOR_WITH_FINALIZE = [...INVIGILATOR, 'FINALIZE'];
const TEACHING_ASSISTANT = ['VIEW_SUBMISSIONS', 'EVALUATE', 'EXPORT_SUBMISSIONS', 'VIEW_QUESTIONS'];

const paths = (capabilities: readonly string[] | null) => visibleTabs(capabilities).map((tab) => tab.path);

describe('capability checks', () => {
  it('answers from the list the server sent and nothing else', () => {
    expect(can(INVIGILATOR, 'MONITOR')).toBe(true);
    expect(can(INVIGILATOR, 'FINALIZE')).toBe(false);
    expect(can(null, 'MONITOR')).toBe(false);
    expect(can(undefined, 'MONITOR')).toBe(false);
    expect(can([], 'MANAGE_EXAM')).toBe(false);
    expect(canAny(TEACHING_ASSISTANT, 'MONITOR', 'VIEW_SUBMISSIONS')).toBe(true);
    expect(canAny(TEACHING_ASSISTANT, 'MONITOR', 'REVIEW_INCIDENTS')).toBe(false);
  });
});

describe('examination tabs', () => {
  it('shows every tab to someone who manages the examination', () => {
    expect(paths(INSTRUCTOR)).toEqual([
      'setup',
      'questions',
      'roster',
      'staff',
      'policy',
      'monitor',
      'incidents',
      'submissions',
      'similarity',
      'extensions',
      'audit',
    ]);
    expect(defaultTab(INSTRUCTOR)).toBe('setup');
  });

  it('shows an invigilator the live tabs only', () => {
    expect(paths(INVIGILATOR)).toEqual(['setup', 'roster', 'policy', 'monitor', 'incidents', 'extensions']);
    expect(defaultTab(INVIGILATOR)).toBe('monitor');
    for (const hidden of ['questions', 'staff', 'submissions', 'similarity', 'audit']) expect(isTabVisible(INVIGILATOR, hidden)).toBe(false);
  });

  it('never shows a teaching assistant the monitor or incidents', () => {
    expect(paths(TEACHING_ASSISTANT)).toEqual(['questions', 'roster', 'submissions']);
    expect(isTabVisible(TEACHING_ASSISTANT, 'monitor')).toBe(false);
    expect(isTabVisible(TEACHING_ASSISTANT, 'incidents')).toBe(false);
    expect(defaultTab(TEACHING_ASSISTANT)).toBe('submissions');
  });

  it('shows nothing without capabilities', () => {
    expect(paths([])).toEqual([]);
    expect(paths(null)).toEqual([]);
    expect(defaultTab([])).toBeNull();
  });

  it('ignores capabilities it does not know', () => {
    expect(paths(['SOMETHING_NEW'])).toEqual([]);
  });
});

describe('lifecycle actions', () => {
  it('offers the steps that are valid from each status', () => {
    expect(lifecycleActions(INSTRUCTOR, 'DRAFT')).toEqual(['publish', 'cancel']);
    expect(lifecycleActions(INSTRUCTOR, 'PUBLISHED')).toEqual(['start', 'cancel']);
    expect(lifecycleActions(INSTRUCTOR, 'ACTIVE')).toEqual(['pause', 'end', 'cancel']);
    expect(lifecycleActions(INSTRUCTOR, 'PAUSED')).toEqual(['resume', 'end', 'cancel']);
    expect(lifecycleActions(INSTRUCTOR, 'ENDED')).toEqual([]);
    expect(lifecycleActions(INSTRUCTOR, 'CANCELLED')).toEqual([]);
  });

  it('offers nothing without MANAGE_EXAM, whatever the status', () => {
    for (const status of ['DRAFT', 'PUBLISHED', 'ACTIVE', 'PAUSED']) {
      expect(lifecycleActions(INVIGILATOR, status)).toEqual([]);
      expect(lifecycleActions(TEACHING_ASSISTANT, status)).toEqual([]);
    }
  });

  it('offers nothing for a status it does not know', () => {
    expect(lifecycleActions(INSTRUCTOR, 'ARCHIVED')).toEqual([]);
  });
});

describe('session actions', () => {
  const active = { state: 'EXAM_ACTIVE', examStatus: 'ACTIVE' };

  it('gives a plain invigilator messaging, suspension and code, but not recovery or finalising', () => {
    expect(sessionActions(INVIGILATOR, active)).toEqual(['message', 'warn', 'suspend', 'viewCode']);
    expect(sessionActions(INVIGILATOR, { state: 'RECOVERY_PENDING', examStatus: 'ACTIVE' })).not.toContain('approveRecovery');
    expect(sessionActions(INVIGILATOR, active)).not.toContain('finalize');
  });

  it('adds recovery and admission only when the invigilator was granted them', () => {
    expect(sessionActions(INVIGILATOR_WITH_RECOVERY, { state: 'RECOVERY_PENDING', examStatus: 'ACTIVE' })).toContain('approveRecovery');
    expect(sessionActions(INVIGILATOR_WITH_RECOVERY, { state: 'WAITING_ROOM', examStatus: 'ACTIVE' })).toContain('admit');
    // Admission needs a running examination: before the start everyone in the waiting room is admitted together.
    expect(sessionActions(INVIGILATOR_WITH_RECOVERY, { state: 'WAITING_ROOM', examStatus: 'PUBLISHED' })).not.toContain('admit');
    expect(sessionActions(INVIGILATOR_WITH_RECOVERY, active)).not.toContain('finalize');
  });

  it('adds finalising only when granted', () => {
    expect(sessionActions(INVIGILATOR_WITH_FINALIZE, active)).toContain('finalize');
    expect(sessionActions(INVIGILATOR_WITH_FINALIZE, { state: 'EXAM_SUSPENDED', examStatus: 'ACTIVE' })).toContain('finalize');
    expect(sessionActions(INVIGILATOR_WITH_FINALIZE, { state: 'SUBMITTED', examStatus: 'ACTIVE' })).not.toContain('finalize');
  });

  it('offers resume instead of suspend for a suspended session', () => {
    const actions = sessionActions(INVIGILATOR, { state: 'EXAM_SUSPENDED', examStatus: 'ACTIVE' });
    expect(actions).toContain('resume');
    expect(actions).not.toContain('suspend');
  });

  it('keeps reinstatement and recovery submissions for those who hold REINSTATE', () => {
    const submitted = { state: 'AUTO_SUBMITTED', examStatus: 'ACTIVE' };
    expect(sessionActions(INSTRUCTOR, submitted)).toEqual(expect.arrayContaining(['reinstate', 'recoverySubmission', 'viewCode']));
    expect(sessionActions(INVIGILATOR_WITH_FINALIZE, submitted)).toEqual(['viewCode']);
    // After the examination ends there is no time to continue in, but a recovery submission is still possible.
    const afterEnd = sessionActions(INSTRUCTOR, { state: 'AUTO_SUBMITTED', examStatus: 'ENDED' });
    expect(afterEnd).not.toContain('reinstate');
    expect(afterEnd).toContain('recoverySubmission');
  });

  it('gives a teaching assistant no session actions at all', () => {
    for (const state of ['EXAM_ACTIVE', 'EXAM_SUSPENDED', 'RECOVERY_PENDING', 'SUBMITTED', 'WAITING_ROOM']) {
      expect(sessionActions(TEACHING_ASSISTANT, { state, examStatus: 'ACTIVE' })).toEqual([]);
    }
  });

  it('offers nothing for a student who has not joined', () => {
    expect(sessionActions(INSTRUCTOR, { state: 'NOT_JOINED', examStatus: 'ACTIVE' })).toEqual([]);
    expect(sessionActions(INSTRUCTOR, { state: null, examStatus: 'ACTIVE' })).toEqual([]);
  });

  it('requires a reason wherever the API does', () => {
    // ReasonIn (min_length=3): suspend, admit, finalize, reinstate, recovery-submission.
    for (const action of ['suspend', 'admit', 'finalize', 'reinstate', 'recoverySubmission'] as const) {
      expect(SESSION_ACTION_REASON[action]).toEqual({ required: true, minLength: 3 });
    }
    // OptionalReasonIn: resume, approve-recovery.
    expect(SESSION_ACTION_REASON.resume.required).toBe(false);
    expect(SESSION_ACTION_REASON.approveRecovery.required).toBe(false);
    // MessageIn.body (min_length=1).
    expect(SESSION_ACTION_REASON.message).toEqual({ required: true, minLength: 1 });
    expect(SESSION_ACTION_REASON.warn).toEqual({ required: true, minLength: 1 });
  });
});

describe('portal sections', () => {
  it('limits administration to system administrators', () => {
    expect(isSystemAdmin(['system_admin'])).toBe(true);
    expect(isSystemAdmin(['instructor', 'invigilator'])).toBe(false);
    expect(isSystemAdmin(null)).toBe(false);
  });

  it('lets instructors and administrators create examinations', () => {
    expect(canCreateExams(['instructor'])).toBe(true);
    expect(canCreateExams(['system_admin'])).toBe(true);
    expect(canCreateExams(['invigilator', 'teaching_assistant'])).toBe(false);
  });

  it('treats an account with only the student role as not staff', () => {
    expect(isStaff(['student'])).toBe(false);
    expect(isStaff(['teaching_assistant'])).toBe(true);
    expect(isStaff([])).toBe(false);
  });
});
