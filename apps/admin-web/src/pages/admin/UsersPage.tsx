import type { Role, UserInfo } from '@securec/shared-types';
import { useEffect, useId, useState, type FormEvent } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal } from '../../components/Dialog';
import { EmptyState, ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { Checkbox, Fieldset, SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Pagination, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { formatDateTime } from '../../lib/format';
import { roleLabel, STAFF_ROLE_OPTIONS } from '../../lib/labels';
import { describeServerPage } from '../../lib/table';
import { backend } from '../../services/api';
import { useAuth } from '../../services/auth';

const PAGE_SIZE = 50;
const EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

interface Secret {
  title: string;
  email: string;
  password: string;
}

export function UsersPage() {
  const { user: me } = useAuth();
  const notify = useToast();
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [role, setRole] = useState<Role | ''>('');
  const [page, setPage] = useState(1);
  const users = useResource((signal) => backend.listUsers({ q: query, role, page, page_size: PAGE_SIZE }, signal), [query, role, page]);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<UserInfo | null>(null);
  const [toggling, setToggling] = useState<UserInfo | null>(null);
  const [resetting, setResetting] = useState<UserInfo | null>(null);
  const [secret, setSecret] = useState<Secret | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(search);
      setPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  return (
    <Section
      title="Users"
      description="Staff accounts are created here. Student accounts are created by importing a roster into an examination."
      actions={
        <Button variant="primary" size="sm" onClick={() => setCreating(true)}>
          Create staff account
        </Button>
      }
    >
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <TextField
          label="Search users"
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Name, email or roll number"
          className="w-64 max-w-full"
        />
        <SelectField
          label="Role"
          value={role}
          onChange={(event) => {
            setRole(event.target.value as Role | '');
            setPage(1);
          }}
          placeholder="Any role"
          options={[...STAFF_ROLE_OPTIONS, 'student' as const].map((value) => ({ value, label: roleLabel(value) }))}
          className="w-52"
        />
      </div>

      <ResourceView resource={users} label="Loading users…">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No users match" />
          ) : (
            <>
              <DataTable caption="User accounts">
                <thead>
                  <tr>
                    <Th>Name</Th>
                    <Th>Email</Th>
                    <Th>Roles</Th>
                    <Th>Status</Th>
                    <Th>Sign-in</Th>
                    <Th>Last sign-in</Th>
                    <Th>Actions</Th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((user) => {
                    const student = user.roles.includes('student');
                    const self = user.id === me?.id;
                    return (
                      <tr key={user.id} className="hover:bg-raised">
                        <Td className="font-medium">
                          {user.full_name}
                          {self ? <span className="ml-1.5 font-normal text-ink-muted">(you)</span> : null}
                        </Td>
                        <Td>{user.email}</Td>
                        <Td>{user.roles.map(roleLabel).join(', ') || '—'}</Td>
                        <Td>
                          {user.is_active ? <Badge tone="success">Active</Badge> : <Badge tone="neutral">Deactivated</Badge>}
                          {user.must_change_password ? (
                            <span className="ml-1.5">
                              <Badge tone="warning">Must change password</Badge>
                            </span>
                          ) : null}
                        </Td>
                        <Td>{user.auth_provider}</Td>
                        <Td className="tabular whitespace-nowrap">{formatDateTime(user.last_login_at)}</Td>
                        <Td className="whitespace-nowrap">
                          <Button size="sm" variant="quiet" onClick={() => setEditing(user)} aria-label={`Edit ${user.full_name}`}>
                            Edit
                          </Button>
                          {!student ? (
                            <Button size="sm" variant="quiet" onClick={() => setResetting(user)} aria-label={`Reset the password of ${user.full_name}`}>
                              Reset password
                            </Button>
                          ) : null}
                          {!self ? (
                            <Button
                              size="sm"
                              variant="quiet"
                              onClick={() => setToggling(user)}
                              aria-label={`${user.is_active ? 'Deactivate' : 'Reactivate'} ${user.full_name}`}
                            >
                              {user.is_active ? 'Deactivate' : 'Reactivate'}
                            </Button>
                          ) : null}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </DataTable>
              <Pagination {...describeServerPage(data.page, data.page_size, data.total, data.items.length)} onPage={setPage} noun="users" />
            </>
          )
        }
      </ResourceView>

      {creating ? (
        <CreateUserDialog
          onClose={() => setCreating(false)}
          onCreated={(created, password) => {
            users.reload();
            if (password) setSecret({ title: `Account created for ${created.full_name}`, email: created.email, password });
            else notify(`Account created for ${created.full_name}.`);
          }}
        />
      ) : null}

      {editing ? <EditUserDialog user={editing} self={editing.id === me?.id} onClose={() => setEditing(null)} onSaved={users.reload} /> : null}

      {toggling ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setToggling(null))}
          title={toggling.is_active ? `Deactivate ${toggling.full_name}?` : `Reactivate ${toggling.full_name}?`}
          description={
            toggling.is_active
              ? 'They are signed out everywhere and cannot sign in until reactivated. Their records are kept.'
              : 'They will be able to sign in again with their existing roles.'
          }
          confirmLabel={toggling.is_active ? 'Deactivate account' : 'Reactivate account'}
          variant={toggling.is_active ? 'danger' : 'primary'}
          onConfirm={async () => {
            await backend.updateUser(toggling.id, { is_active: !toggling.is_active });
            notify(toggling.is_active ? 'Account deactivated.' : 'Account reactivated.');
            users.reload();
          }}
        />
      ) : null}

      {resetting ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setResetting(null))}
          title={`Reset the password of ${resetting.full_name}?`}
          description="Their current password stops working and they are signed out everywhere. You will be shown a one-time password to give them; they must choose a new one when they sign in."
          confirmLabel="Reset password"
          variant="danger"
          onConfirm={async () => {
            const result = await backend.resetPassword(resetting.id);
            users.reload();
            setSecret({ title: `Password reset for ${resetting.full_name}`, email: resetting.email, password: result.temporary_password });
          }}
        />
      ) : null}

      {secret ? <SecretDialog secret={secret} onClose={() => setSecret(null)} /> : null}
    </Section>
  );
}

/** Shows a one-time password exactly once. It is held in memory only and discarded when the dialog closes. */
function SecretDialog({ secret, onClose }: { secret: Secret; onClose: () => void }) {
  const [copied, setCopied] = useState<'yes' | 'failed' | null>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(secret.password);
      setCopied('yes');
    } catch {
      setCopied('failed');
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={secret.title}
      description={`Give this one-time password to ${secret.email} over a channel you trust.`}
      size="sm"
      footer={
        <>
          <Button onClick={() => void copy()}>Copy password</Button>
          <Button variant="primary" onClick={onClose}>
            I have noted it
          </Button>
        </>
      }
    >
      <Notice tone="warning" role="alert" title="This password cannot be shown again">
        Only its hash is stored. If it is lost, reset the password again. The user must change it at their first sign-in.
      </Notice>
      <p className="mt-3 text-xs font-medium text-ink-muted">One-time password</p>
      <p className="mt-0.5 rounded-md border border-line bg-raised px-3 py-2 font-mono text-lg break-all select-all" data-testid="one-time-password">
        {secret.password}
      </p>
      <p role="status" className="mt-2 min-h-5 text-sm text-ink-muted">
        {copied === 'yes' ? 'Copied to the clipboard.' : copied === 'failed' ? 'Could not copy. Select the password and copy it yourself.' : ''}
      </p>
    </Modal>
  );
}

function RoleChoices({ roles, onChange, disabledRole }: { roles: Role[]; onChange: (roles: Role[]) => void; disabledRole?: Role }) {
  return (
    <Fieldset legend="Roles">
      <div className="space-y-1.5">
        {STAFF_ROLE_OPTIONS.map((role) => (
          <Checkbox
            key={role}
            label={roleLabel(role)}
            checked={roles.includes(role)}
            disabled={role === disabledRole}
            hint={role === disabledRole ? 'You cannot remove your own administrator role.' : undefined}
            onChange={(event) => onChange(event.target.checked ? [...roles, role] : roles.filter((item) => item !== role))}
          />
        ))}
      </div>
    </Fieldset>
  );
}

function CreateUserDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (user: UserInfo, temporaryPassword: string | null) => void }) {
  const { config } = useAuth();
  const action = useAction();
  const formId = useId();
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [roles, setRoles] = useState<Role[]>(['invigilator']);
  const [touched, setTouched] = useState(false);

  const problems = {
    email: EMAIL.test(email.trim()) ? '' : 'Enter a valid email address.',
    name: name.trim() ? '' : 'Enter the full name.',
    roles: roles.length > 0 ? '' : 'Choose at least one role.',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid) return;
    const created = await action.run(() => backend.createUser({ email: email.trim(), full_name: name.trim(), roles }));
    if (created) {
      const { temporary_password: password, ...user } = created;
      onCreated(user, password ?? null);
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title="Create staff account"
      description={
        config?.oidc_enabled
          ? 'The user signs in with their institution account. No password is issued.'
          : 'A one-time password is generated. You will see it once, on the next screen.'
      }
      size="md"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Creating…">
            Create account
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <TextField label="Email" type="email" required autoComplete="off" maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} error={touched ? problems.email || undefined : undefined} />
        <TextField label="Full name" required autoComplete="off" maxLength={200} value={name} onChange={(event) => setName(event.target.value)} error={touched ? problems.name || undefined : undefined} />
        <RoleChoices roles={roles} onChange={setRoles} />
        {touched && problems.roles ? <Notice tone="danger" role="alert" title={problems.roles} /> : null}
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}

function EditUserDialog({ user, self, onClose, onSaved }: { user: UserInfo; self: boolean; onClose: () => void; onSaved: () => void }) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const student = user.roles.includes('student');
  const [name, setName] = useState(user.full_name);
  const [roles, setRoles] = useState<Role[]>(user.roles);
  const [touched, setTouched] = useState(false);

  const rolesChanged = [...roles].sort().join() !== [...user.roles].sort().join();
  const problems = {
    name: name.trim() ? '' : 'Enter the full name.',
    roles: roles.length > 0 ? '' : 'Choose at least one role.',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid) return;
    const changes: { full_name?: string; roles?: Role[] } = {};
    if (name.trim() !== user.full_name) changes.full_name = name.trim();
    if (rolesChanged && !student) changes.roles = roles;
    if (Object.keys(changes).length === 0) {
      onClose();
      return;
    }
    const saved = await action.run(() => backend.updateUser(user.id, changes));
    if (saved) {
      notify('Account updated.');
      onSaved();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={`Edit ${user.full_name}`}
      description={user.email}
      size="md"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Saving…">
            Save changes
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <TextField label="Full name" required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} error={touched ? problems.name || undefined : undefined} />
        {student ? (
          <Notice tone="info" title="Student account">
            A student account cannot hold staff roles. Its examination details come from the roster.
          </Notice>
        ) : (
          <>
            <RoleChoices roles={roles} onChange={setRoles} disabledRole={self ? 'system_admin' : undefined} />
            {touched && problems.roles ? <Notice tone="danger" role="alert" title={problems.roles} /> : null}
            {rolesChanged ? (
              <Notice tone="warning" title="Changing roles signs the user out">
                They must sign in again. Assignments to examinations are not changed, but a duty may stop working if its role is removed.
              </Notice>
            ) : null}
          </>
        )}
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}
