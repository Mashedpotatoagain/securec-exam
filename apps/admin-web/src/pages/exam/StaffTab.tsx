import type { Role, UserInfo } from '@securec/shared-types';
import { useEffect, useId, useState, type FormEvent } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal } from '../../components/Dialog';
import { EmptyState, ErrorNotice, ResourceView } from '../../components/Feedback';
import { Checkbox, SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { dutyLabel, roleLabel } from '../../lib/labels';
import { backend } from '../../services/api';
import type { Group, StaffAssignment, StaffDuty } from '../../types/api';
import { useExam } from './ExamLayout';

const DUTIES: readonly StaffDuty[] = ['INVIGILATOR', 'TEACHING_ASSISTANT', 'CO_INSTRUCTOR'];

/** The roles that may hold each duty, as enforced by the server. */
const ROLES_FOR_DUTY: Record<StaffDuty, readonly Role[]> = {
  CO_INSTRUCTOR: ['instructor', 'system_admin'],
  INVIGILATOR: ['invigilator', 'instructor'],
  TEACHING_ASSISTANT: ['teaching_assistant', 'instructor'],
};

const DUTY_HELP: Record<StaffDuty, string> = {
  INVIGILATOR: 'Monitors students live, reviews incidents, sends messages and suspends. Recovery and finalising only if granted below.',
  TEACHING_ASSISTANT: 'Sees submissions and results, records marks and exports. No live monitoring, incidents or code in progress.',
  CO_INSTRUCTOR: 'Full control of this examination, the same as its instructor.',
};

export function StaffTab() {
  const { exam } = useExam();
  const notify = useToast();
  const staff = useResource((signal) => backend.listStaff(exam.id, signal), [exam.id]);
  const groups = useResource((signal) => backend.listGroups(exam.id, signal), [exam.id]);
  const [editing, setEditing] = useState<StaffAssignment | 'new' | null>(null);
  const [removing, setRemoving] = useState<StaffAssignment | null>(null);

  return (
    <Section
      title="Staff on this examination"
      description="The instructor who created the examination and the instructors of its course already have full control and are not listed here."
      actions={
        <Button variant="primary" size="sm" onClick={() => setEditing('new')}>
          Assign staff
        </Button>
      }
    >
      <ResourceView resource={staff} label="Loading staff…">
        {(list) =>
          list.length === 0 ? (
            <EmptyState title="No one has been assigned">Assign invigilators before the examination starts so they can monitor it.</EmptyState>
          ) : (
            <DataTable caption="Staff assigned to this examination">
              <thead>
                <tr>
                  <Th>Name</Th>
                  <Th>Email</Th>
                  <Th>Duty</Th>
                  <Th>Group</Th>
                  <Th>Permissions</Th>
                  <Th>Actions</Th>
                </tr>
              </thead>
              <tbody>
                {list.map((member) => (
                  <tr key={member.user_id} className="hover:bg-raised">
                    <Td className="font-medium">{member.name}</Td>
                    <Td>{member.email}</Td>
                    <Td>{dutyLabel(member.duty)}</Td>
                    <Td>{member.group ?? 'Every group'}</Td>
                    <Td>
                      {member.duty === 'INVIGILATOR' ? (
                        <span className="flex flex-wrap gap-1">
                          <Badge tone={member.can_authorize_recovery ? 'info' : 'neutral'}>
                            {member.can_authorize_recovery ? 'May authorise recovery' : 'No recovery'}
                          </Badge>
                          <Badge tone={member.can_finalize ? 'info' : 'neutral'}>{member.can_finalize ? 'May finalise' : 'No finalising'}</Badge>
                        </span>
                      ) : (
                        <span className="text-ink-muted">Set by the duty</span>
                      )}
                    </Td>
                    <Td className="whitespace-nowrap">
                      <Button size="sm" variant="quiet" onClick={() => setEditing(member)} aria-label={`Change the assignment of ${member.name}`}>
                        Change
                      </Button>
                      <Button size="sm" variant="quiet" onClick={() => setRemoving(member)} aria-label={`Remove ${member.name} from this examination`}>
                        Remove
                      </Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )
        }
      </ResourceView>

      {editing ? (
        <AssignDialog
          examId={exam.id}
          existing={editing === 'new' ? null : editing}
          groups={groups.data ?? []}
          onClose={() => setEditing(null)}
          onSaved={staff.reload}
        />
      ) : null}

      {removing ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setRemoving(null))}
          title={`Remove ${removing.name} from this examination?`}
          description="They lose access to this examination immediately. Their account is not changed."
          confirmLabel="Remove"
          variant="danger"
          onConfirm={async () => {
            await backend.removeStaff(exam.id, removing.user_id);
            notify(`${removing.name} was removed.`);
            staff.reload();
          }}
        />
      ) : null}
    </Section>
  );
}

function AssignDialog({
  examId,
  existing,
  groups,
  onClose,
  onSaved,
}: {
  examId: string;
  existing: StaffAssignment | null;
  groups: readonly Group[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const [duty, setDuty] = useState<StaffDuty>(existing?.duty ?? 'INVIGILATOR');
  const [userId, setUserId] = useState(existing?.user_id ?? '');
  const [groupId, setGroupId] = useState(existing?.group_id ?? '');
  const [recovery, setRecovery] = useState(existing?.can_authorize_recovery ?? true);
  const [finalize, setFinalize] = useState(existing?.can_finalize ?? false);
  const [search, setSearch] = useState('');
  const [candidates, setCandidates] = useState<UserInfo[]>([]);
  const [lookupError, setLookupError] = useState<unknown>(null);
  const [touched, setTouched] = useState(false);

  // Look up staff accounts as the instructor types. Only accounts that may hold the chosen duty are offered.
  useEffect(() => {
    if (existing) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      backend.listUsers({ q: search.trim(), page_size: 100 }, controller.signal).then(
        (page) => {
          setLookupError(null);
          setCandidates(page.items.filter((user) => user.is_active && user.roles.some((role) => ROLES_FOR_DUTY[duty].includes(role))));
        },
        (error: unknown) => {
          if (!controller.signal.aborted) setLookupError(error);
        },
      );
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [search, duty, existing]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!userId) return;
    const saved = await action.run(() =>
      backend.assignStaff(examId, {
        user_id: userId,
        duty,
        group_id: duty === 'CO_INSTRUCTOR' ? null : groupId || null,
        can_authorize_recovery: duty === 'INVIGILATOR' ? recovery : false,
        can_finalize: duty === 'INVIGILATOR' ? finalize : false,
      }),
    );
    if (saved) {
      notify(existing ? 'Assignment updated.' : 'Staff member assigned.');
      onSaved();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={existing ? `Change the assignment of ${existing.name}` : 'Assign staff'}
      size="md"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Saving…">
            {existing ? 'Save assignment' : 'Assign'}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <SelectField
          label="Duty"
          value={duty}
          onChange={(event) => {
            setDuty(event.target.value as StaffDuty);
            if (!existing) setUserId('');
          }}
          options={DUTIES.map((value) => ({ value, label: dutyLabel(value) }))}
          hint={DUTY_HELP[duty]}
        />
        {existing ? (
          <p className="text-sm">
            <span className="text-ink-muted">Staff member: </span>
            {existing.name} ({existing.email})
          </p>
        ) : (
          <>
            <TextField
              label="Find a staff account"
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Name or email"
              hint={`Accounts with one of these roles are listed: ${ROLES_FOR_DUTY[duty].map(roleLabel).join(', ')}.`}
            />
            <ErrorNotice error={lookupError} />
            <SelectField
              label="Staff member"
              required
              value={userId}
              onChange={(event) => setUserId(event.target.value)}
              placeholder={candidates.length === 0 ? 'No matching accounts' : 'Choose a staff member'}
              options={candidates.map((user) => ({ value: user.id, label: `${user.full_name} · ${user.email}` }))}
              error={touched && !userId ? 'Choose a staff member.' : undefined}
            />
          </>
        )}
        {duty !== 'CO_INSTRUCTOR' ? (
          <SelectField
            label="Limit to one group"
            value={groupId}
            onChange={(event) => setGroupId(event.target.value)}
            placeholder="Every group"
            options={groups.map((group) => ({ value: group.id, label: `${group.name} (${group.students} students)` }))}
            hint="Optional. A group-limited member sees and acts on that group's students only. Groups come from the roster."
          />
        ) : null}
        {duty === 'INVIGILATOR' ? (
          <div className="space-y-2">
            <Checkbox
              label="May authorise recovery"
              hint="Approve a student's return after a crash or disconnection, admit late students and re-issue one credential."
              checked={recovery}
              onChange={(event) => setRecovery(event.target.checked)}
            />
            <Checkbox
              label="May finalise a session"
              hint="End one student's examination with their latest saved work."
              checked={finalize}
              onChange={(event) => setFinalize(event.target.checked)}
            />
          </div>
        ) : null}
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}
