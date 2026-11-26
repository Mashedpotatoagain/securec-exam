import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Button } from '../../components/Button';
import { ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { Checkbox, SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { can } from '../../lib/capabilities';
import { humanise, parseInteger } from '../../lib/format';
import { categoryLabel, describeAction, enforcementOptionsFor, isAdvisoryCategory } from '../../lib/labels';
import { backend } from '../../services/api';
import type { Policy, PolicyBundle } from '../../types/api';
import { useExam } from './ExamLayout';

type NumericKey =
  | 'warn_limit'
  | 'autosave_local_ms'
  | 'autosave_sync_ms'
  | 'heartbeat_interval_s'
  | 'heartbeat_warning_s'
  | 'heartbeat_disconnect_s'
  | 'offline_grace_seconds'
  | 'max_displays'
  | 'focus_confirm_ms'
  | 'large_insert_threshold'
  | 'compile_rate_per_minute'
  | 'submission_retention_days'
  | 'incident_retention_days';

interface NumericField {
  key: NumericKey;
  label: string;
  min: number;
  max: number;
  hint?: string;
  optional?: boolean;
}

const AUTOSAVE_FIELDS: NumericField[] = [
  { key: 'autosave_local_ms', label: 'Save to the student’s disk every (ms)', min: 500, max: 60000 },
  { key: 'autosave_sync_ms', label: 'Send to the server every (ms)', min: 1000, max: 120000 },
];
const HEARTBEAT_FIELDS: NumericField[] = [
  { key: 'heartbeat_interval_s', label: 'Heartbeat every (s)', min: 2, max: 60 },
  { key: 'heartbeat_warning_s', label: 'Show as unstable after (s)', min: 5, max: 300, hint: 'Must be less than the disconnect time.' },
  { key: 'heartbeat_disconnect_s', label: 'Show as disconnected after (s)', min: 10, max: 600 },
  { key: 'offline_grace_seconds', label: 'Offline grace period (s)', min: 0, max: 3600, hint: 'Used by the limited-offline mode.' },
];
const BEHAVIOUR_FIELDS: NumericField[] = [
  { key: 'warn_limit', label: 'Warnings before suspension', min: 0, max: 20, hint: 'For categories set to "Warn, then suspend".' },
  { key: 'max_displays', label: 'Displays allowed', min: 1, max: 6 },
  { key: 'focus_confirm_ms', label: 'Focus loss confirmed after (ms)', min: 250, max: 10000 },
  { key: 'large_insert_threshold', label: 'Large insertion threshold (characters)', min: 50, max: 100000 },
  { key: 'compile_rate_per_minute', label: 'Compile and run requests per minute', min: 1, max: 120 },
];
const RETENTION_FIELDS: NumericField[] = [
  { key: 'submission_retention_days', label: 'Keep submissions for (days)', min: 1, max: 3650, optional: true, hint: 'Leave empty for the institution default.' },
  { key: 'incident_retention_days', label: 'Keep monitoring and incident data for (days)', min: 1, max: 3650, optional: true, hint: 'Leave empty for the institution default.' },
];
const ALL_NUMERIC = [...AUTOSAVE_FIELDS, ...HEARTBEAT_FIELDS, ...BEHAVIOUR_FIELDS, ...RETENTION_FIELDS];

type ToggleKey =
  | 'allow_internal_clipboard'
  | 'allow_code_completion'
  | 'allow_question_submit'
  | 'allow_self_resume_same_device'
  | 'record_foreground_process'
  | 'content_protection';

const TOGGLES: { key: ToggleKey; label: string; hint: string }[] = [
  { key: 'allow_internal_clipboard', label: 'Allow copy and paste inside the editor', hint: 'Pasting from other applications is always blocked.' },
  { key: 'allow_code_completion', label: 'Allow code completion', hint: 'Keyword and identifier suggestions in the editor.' },
  { key: 'allow_question_submit', label: 'Allow marking single questions as submitted', hint: 'Students can still change them until the final submission.' },
  { key: 'allow_self_resume_same_device', label: 'Allow students to resume on the same device without approval', hint: 'After a crash or restart. A different device always needs staff approval.' },
  { key: 'record_foreground_process', label: 'Record the name of the application that took focus', hint: 'Stored with focus-loss events for review.' },
  { key: 'content_protection', label: 'Protect the examination window from screen capture', hint: 'Where the operating system supports it.' },
];

interface Draft {
  preset: string;
  enforcement: Record<string, string>;
  numbers: Record<NumericKey, string>;
  limits: Record<string, string>;
  toggles: Record<ToggleKey, boolean>;
  connectivity: Policy['connectivity_mode'];
  mandatory: string[];
  verified: string[];
  prohibited: string;
}

function toDraft(policy: Policy, bundle: PolicyBundle): Draft {
  const numbers = {} as Record<NumericKey, string>;
  for (const field of ALL_NUMERIC) {
    const value = policy[field.key];
    numbers[field.key] = value === null || value === undefined ? '' : String(value);
  }
  const limits: Record<string, string> = {};
  for (const key of Object.keys(bundle.default_limits)) limits[key] = String(policy.limits?.[key] ?? bundle.default_limits[key] ?? '');
  const toggles = {} as Record<ToggleKey, boolean>;
  for (const toggle of TOGGLES) toggles[toggle.key] = Boolean(policy[toggle.key]);
  return {
    preset: policy.preset,
    enforcement: { ...policy.enforcement },
    numbers,
    limits,
    toggles,
    connectivity: policy.connectivity_mode,
    mandatory: [...(policy.mandatory_checks ?? [])],
    verified: [...(policy.verified_checks ?? [])],
    prohibited: (policy.prohibited_categories ?? []).join(', '),
  };
}

export function PolicyTab() {
  const { exam, reload: reloadExam } = useExam();
  const bundle = useResource((signal) => backend.getPolicy(exam.id, signal), [exam.id]);
  const editable = can(exam.capabilities, 'MANAGE_EXAM') && exam.status !== 'ENDED' && exam.status !== 'CANCELLED';

  return (
    <ResourceView resource={bundle} label="Loading the policy…">
      {(data) => (
        <PolicyForm
          key={JSON.stringify(data.policy)}
          examId={exam.id}
          running={exam.status === 'ACTIVE' || exam.status === 'PAUSED'}
          bundle={data}
          editable={editable}
          onSaved={(policy) => {
            bundle.setData({ ...data, policy });
            reloadExam();
          }}
        />
      )}
    </ResourceView>
  );
}

function PolicyForm({
  examId,
  running,
  bundle,
  editable,
  onSaved,
}: {
  examId: string;
  running: boolean;
  bundle: PolicyBundle;
  editable: boolean;
  onSaved: (policy: Policy) => void;
}) {
  const notify = useToast();
  const action = useAction();
  const [draft, setDraft] = useState<Draft>(() => toDraft(bundle.policy, bundle));
  const [touched, setTouched] = useState(false);
  const [dirty, setDirty] = useState(false);
  const checks = useMemo(() => [...bundle.server_checks, ...bundle.client_checks], [bundle]);

  // Warn before leaving the page with unsaved changes.
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  function update(change: Partial<Draft>) {
    setDraft((current) => ({ ...current, ...change }));
    setDirty(true);
  }

  function choosePreset(preset: string) {
    const rules = bundle.presets[preset];
    update(rules ? { preset, enforcement: { ...rules } } : { preset });
  }

  function numberProblem(field: NumericField, text: string): string {
    if (text.trim() === '') return field.optional ? '' : 'Enter a number.';
    const value = parseInteger(text);
    if (value === null || value < field.min || value > field.max) return `Enter a whole number from ${field.min} to ${field.max}.`;
    return '';
  }

  function limitProblem(key: string, text: string): string {
    const value = parseInteger(text);
    const ceiling = bundle.limit_ceilings[key];
    if (value === null || value <= 0) return 'Enter a positive whole number.';
    if (ceiling !== undefined && value > ceiling) return `The maximum is ${ceiling}.`;
    return '';
  }

  const numberProblems = Object.fromEntries(ALL_NUMERIC.map((field) => [field.key, numberProblem(field, draft.numbers[field.key])]));
  const limitProblems = Object.fromEntries(Object.keys(draft.limits).map((key) => [key, limitProblem(key, draft.limits[key] ?? '')]));
  const heartbeatProblem =
    !numberProblems.heartbeat_warning_s &&
    !numberProblems.heartbeat_disconnect_s &&
    Number(draft.numbers.heartbeat_warning_s) >= Number(draft.numbers.heartbeat_disconnect_s)
      ? 'The unstable time must be less than the disconnect time.'
      : '';
  const invalid = Object.values(numberProblems).some(Boolean) || Object.values(limitProblems).some(Boolean) || Boolean(heartbeatProblem);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid) return;
    const changes: Partial<Policy> = {
      preset: draft.preset,
      // An advisory category is always sent as "Record only", whatever an older policy held.
      enforcement: Object.fromEntries(
        Object.entries(draft.enforcement).map(([category, action]) => [category, isAdvisoryCategory(category) ? 'MONITOR_ONLY' : action]),
      ),
      connectivity_mode: draft.connectivity,
      mandatory_checks: draft.mandatory,
      verified_checks: draft.verified,
      prohibited_categories: draft.prohibited
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
      limits: Object.fromEntries(Object.entries(draft.limits).map(([key, value]) => [key, Number(value)])),
      ...draft.toggles,
    };
    for (const field of ALL_NUMERIC) {
      const text = draft.numbers[field.key].trim();
      // An empty optional field is left out: the server keeps what it has.
      if (text !== '') (changes as Record<string, unknown>)[field.key] = Number(text);
    }
    const saved = await action.run(() => backend.updatePolicy(examId, changes));
    if (saved) {
      setDirty(false);
      notify('Policy saved.');
      onSaved(saved);
    }
  }

  const numericField = (field: NumericField) => (
    <TextField
      key={field.key}
      label={field.label}
      inputMode="numeric"
      disabled={!editable}
      value={draft.numbers[field.key]}
      onChange={(event) => update({ numbers: { ...draft.numbers, [field.key]: event.target.value } })}
      hint={field.hint ?? `${field.min} to ${field.max}.`}
      error={touched || draft.numbers[field.key] !== '' ? numberProblems[field.key] || undefined : undefined}
    />
  );

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      {!editable ? (
        <Notice tone="info" title="Read only">
          You can see the policy that applies to this examination. Only those who manage the examination can change it.
        </Notice>
      ) : null}
      {editable && running ? (
        <Notice tone="warning" title="The examination is running">
          Changes apply from the next event and the next time each student's application fetches the policy. Avoid changing enforcement while students are
          writing unless you have to.
        </Notice>
      ) : null}

      <Section title="Enforcement" description="What happens when the student application reports each kind of event. Automatic finalising only ever follows a confirmed condition; anything less certain is suspended for review instead. Advisory categories are only ever recorded.">
        <div className="mb-3 max-w-md">
          <SelectField
            label="Preset"
            disabled={!editable}
            value={draft.preset}
            onChange={(event) => choosePreset(event.target.value)}
            options={[
              ...Object.keys(bundle.presets).map((name) => ({ value: name, label: humanise(name) })),
              { value: 'CUSTOM', label: 'Custom' },
            ]}
            hint="Choosing a preset fills in the table below. Changing any row afterwards makes the policy custom."
          />
        </div>
        <DataTable caption="Enforcement action for each event category">
          <thead>
            <tr>
              <Th>Event category</Th>
              <Th>Action</Th>
            </tr>
          </thead>
          <tbody>
            {bundle.configurable_categories.map((category) => {
              const id = `policy-action-${category}`;
              // The server accepts only "Record only" for an advisory category, so nothing else is offered.
              const advisory = isAdvisoryCategory(category);
              return (
                <tr key={category}>
                  <Td>
                    <label htmlFor={id} className="font-medium">
                      {categoryLabel(category)}
                    </label>
                  </Td>
                  <Td>
                    <select
                      id={id}
                      disabled={!editable}
                      aria-describedby={advisory ? `${id}-hint` : undefined}
                      className="block w-full max-w-xs rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink disabled:bg-raised disabled:text-ink-muted"
                      value={advisory ? 'MONITOR_ONLY' : (draft.enforcement[category] ?? 'MONITOR_ONLY')}
                      onChange={(event) => update({ preset: 'CUSTOM', enforcement: { ...draft.enforcement, [category]: event.target.value } })}
                    >
                      {enforcementOptionsFor(category).map((option) => (
                        <option key={option} value={option}>
                          {describeAction(option).label}
                        </option>
                      ))}
                    </select>
                    {advisory ? (
                      <p id={`${id}-hint`} className="mt-1 text-xs text-ink-muted">
                        Advisory: recorded for reviewers, never enforced.
                      </p>
                    ) : null}
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </DataTable>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{BEHAVIOUR_FIELDS.map(numericField)}</div>
      </Section>

      <Section title="Autosave and heartbeat">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {AUTOSAVE_FIELDS.map(numericField)}
          {HEARTBEAT_FIELDS.map(numericField)}
          <SelectField
            label="Connectivity"
            disabled={!editable}
            value={draft.connectivity}
            onChange={(event) => update({ connectivity: event.target.value as Policy['connectivity_mode'] })}
            options={[
              { value: 'STRICT', label: 'Strict: editing needs a live connection' },
              { value: 'LIMITED_OFFLINE', label: 'Limited offline: keep working during the grace period' },
            ]}
          />
        </div>
        {heartbeatProblem ? <Notice tone="danger" role="alert" title={heartbeatProblem} className="mt-3" /> : null}
      </Section>

      <Section title="Student application">
        <div className="grid gap-3 sm:grid-cols-2">
          {TOGGLES.map((toggle) => (
            <Checkbox
              key={toggle.key}
              label={toggle.label}
              hint={toggle.hint}
              disabled={!editable}
              checked={draft.toggles[toggle.key]}
              onChange={(event) => update({ toggles: { ...draft.toggles, [toggle.key]: event.target.checked } })}
            />
          ))}
        </div>
        <div className="mt-3 max-w-xl">
          <TextField
            label="Prohibited application categories"
            disabled={!editable}
            value={draft.prohibited}
            onChange={(event) => update({ prohibited: event.target.value })}
            hint="Separate categories with commas, for example: remote_access, screen_sharing, screen_capture."
          />
        </div>
      </Section>

      <Section title="Compile and run limits" description="Applied to every compile, run and evaluation. A question or test case may set tighter values.">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Object.keys(draft.limits).map((key) => (
            <TextField
              key={key}
              label={humanise(key)}
              inputMode="numeric"
              disabled={!editable}
              value={draft.limits[key] ?? ''}
              onChange={(event) => update({ limits: { ...draft.limits, [key]: event.target.value } })}
              hint={`Default ${bundle.default_limits[key]}, maximum ${bundle.limit_ceilings[key]}.`}
              error={limitProblems[key] || undefined}
            />
          ))}
        </div>
      </Section>

      <Section title="Pre-examination checks" description="A mandatory check blocks entry when it detects a problem. A check marked as verified must also be positively confirmed, which some platforms cannot do for every check.">
        <DataTable caption="Pre-examination checks">
          <thead>
            <tr>
              <Th>Check</Th>
              <Th>Reported by</Th>
              <Th>Mandatory</Th>
              <Th>Must be verified</Th>
            </tr>
          </thead>
          <tbody>
            {checks.map((check) => {
              const mandatory = draft.mandatory.includes(check);
              const verified = draft.verified.includes(check);
              const toggle = (list: string[], on: boolean) => (on ? [...list, check] : list.filter((item) => item !== check));
              return (
                <tr key={check}>
                  <Td className="font-medium">{humanise(check)}</Td>
                  <Td>{bundle.server_checks.includes(check) ? 'Server' : 'Student application'}</Td>
                  <Td>
                    <Checkbox
                      label={<span className="sr-only">{humanise(check)} is mandatory</span>}
                      disabled={!editable}
                      checked={mandatory}
                      onChange={(event) => update({ mandatory: toggle(draft.mandatory, event.target.checked) })}
                    />
                  </Td>
                  <Td>
                    <Checkbox
                      label={<span className="sr-only">{humanise(check)} must be verified</span>}
                      disabled={!editable}
                      checked={verified}
                      onChange={(event) => update({ verified: toggle(draft.verified, event.target.checked) })}
                    />
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </DataTable>
      </Section>

      <Section title="Retention">
        <div className="grid gap-3 sm:grid-cols-2">{RETENTION_FIELDS.map(numericField)}</div>
      </Section>

      {editable ? (
        <div className="sticky bottom-0 -mx-1 flex flex-wrap items-start gap-3 border-t border-line bg-canvas px-1 py-3">
          <Button type="submit" variant="primary" busy={action.pending} busyLabel="Saving…">
            Save policy
          </Button>
          <Button
            disabled={!dirty || action.pending}
            onClick={() => {
              setDraft(toDraft(bundle.policy, bundle));
              setDirty(false);
              setTouched(false);
              action.reset();
            }}
          >
            Discard changes
          </Button>
          <div className="min-w-0 flex-1">
            {touched && invalid ? <Notice tone="danger" role="alert" title="Some values are not valid. Correct the marked fields and save again." /> : null}
            <ErrorNotice error={action.error} />
            {dirty && !action.error && !(touched && invalid) ? <p className="pt-1.5 text-sm text-ink-muted">You have unsaved changes.</p> : null}
          </div>
        </div>
      ) : null}
    </form>
  );
}
