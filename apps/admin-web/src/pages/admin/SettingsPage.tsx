import { useState, type FormEvent } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog } from '../../components/Dialog';
import { ErrorNotice, Notice, ResourceView } from '../../components/Feedback';
import { TextArea, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { countEntries, humanise, parseInteger } from '../../lib/format';
import { backend } from '../../services/api';
import type { InstitutionSetting, RetentionReport } from '../../types/api';

/** Settings whose value is a number of days; the others are text. */
const isDays = (key: string) => key.endsWith('_days');
const settingLabel = (key: string) => (key === 'privacy_notice_url' ? 'Privacy notice URL' : humanise(key));
const isLongText = (key: string) => key === 'contest_procedure' || key === 'support_contact';

export function SettingsPage() {
  const settings = useResource((signal) => backend.listSettings(signal), []);
  return (
    <div className="space-y-4">
      <Section
        title="Institution settings"
        description="Institution name, Support contact, Contest procedure and Privacy notice URL are sent to the student application together with its sign-in configuration. Submission retention days and Incident retention days are used by the retention job for every examination that does not set its own value on its Policy tab; when neither is set, the server default applies."
      >
        <ResourceView resource={settings} label="Loading settings…">
          {(list) => (
            <ul className="divide-y divide-line">
              {list.map((setting) => (
                <li key={setting.key} className="py-3 first:pt-0 last:pb-0">
                  <SettingForm setting={setting} onSaved={settings.reload} />
                </li>
              ))}
            </ul>
          )}
        </ResourceView>
      </Section>
      <RetentionSection />
    </div>
  );
}

/**
 * Runs the retention job now instead of waiting for its daily run. Deleting
 * one student's data on request has no screen here: it is an API call.
 */
function RetentionSection() {
  const notify = useToast();
  const exams = useResource((signal) => backend.listExams(signal), []);
  const [confirming, setConfirming] = useState(false);
  const [report, setReport] = useState<RetentionReport | null>(null);
  const examName = (id: string) => {
    const exam = (exams.data ?? []).find((item) => item.id === id);
    return exam ? `${exam.course?.code ?? ''} ${exam.name}`.trim() : id;
  };

  return (
    <Section
      title="Data retention"
      description="The server applies the retention periods once a day to examinations that have ended or been cancelled. The period for each kind of data is the examination's own policy value, then the setting above, then the server default. Audit entries are never deleted."
    >
      <Button variant="danger" onClick={() => setConfirming(true)}>
        Run retention now
      </Button>

      {report ? (
        <div className="mt-3" role="status" data-testid="retention-report">
          {report.defaults ? (
            <p className="mb-2 text-sm text-ink-muted">
              Periods used for examinations without their own: submissions {report.defaults.submission_retention_days} days, monitoring and incident data{' '}
              {report.defaults.incident_retention_days} days.
            </p>
          ) : null}
          {report.examinations.length === 0 ? (
            <Notice tone="info" title="Nothing was due for deletion">
              No finished examination has data older than its retention period.
            </Notice>
          ) : (
            <>
              <h3 className="mb-1.5 text-sm font-semibold text-ink">
                Removed from {report.examinations.length} {report.examinations.length === 1 ? 'examination' : 'examinations'}
              </h3>
              <DataTable caption="Data removed by this retention run">
                <thead>
                  <tr>
                    <Th>Examination</Th>
                    <Th>Monitoring and incident data</Th>
                    <Th>Submission data</Th>
                  </tr>
                </thead>
                <tbody>
                  {report.examinations.map((entry) => (
                    <tr key={entry.exam_id}>
                      <Td className="font-medium">{examName(entry.exam_id)}</Td>
                      <Td>
                        <Counts counts={entry.incident_data} />
                      </Td>
                      <Td>
                        <Counts counts={entry.submission_data} />
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </>
          )}
        </div>
      ) : null}

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Apply the retention periods now?"
        description="Data of finished examinations that is older than its retention period is deleted now, instead of at the next daily run. Deleted data cannot be restored from this portal. The run is recorded in the audit log."
        confirmLabel="Run retention now"
        variant="danger"
        onConfirm={async () => {
          const result = await backend.runRetention();
          setReport(result);
          notify(result.examinations.length === 0 ? 'Retention run finished. Nothing was due.' : 'Retention run finished.');
        }}
      />
    </Section>
  );
}

function Counts({ counts }: { counts: Record<string, number> | undefined }) {
  const entries = countEntries(counts);
  if (entries.length === 0) return <span className="text-ink-muted">Nothing removed</span>;
  return (
    <span className="tabular">
      {entries.map(([label, count]) => `${label}: ${count}`).join(' · ')}
    </span>
  );
}

function SettingForm({ setting, onSaved }: { setting: InstitutionSetting; onSaved: () => void }) {
  const notify = useToast();
  const action = useAction();
  const initial = setting.value === null || setting.value === undefined ? '' : String(setting.value);
  const [value, setValue] = useState(initial);
  const days = isDays(setting.key);
  const number = parseInteger(value);
  const problem = days
    ? number === null || number < 1 || number > 3650
      ? 'Enter a number of days from 1 to 3650.'
      : ''
    : value.length > 2000
      ? 'Enter at most 2000 characters.'
      : // The student application shows this as a link, and the server accepts only https.
        setting.key.endsWith('_url') && value.trim() !== '' && !/^https:\/\//i.test(value.trim())
        ? 'Enter an address that starts with https://, or leave it empty.'
        : '';
  const changed = value !== initial;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (problem || !changed) return;
    const saved = await action.run(() => backend.updateSetting(setting.key, days ? (number as number) : value));
    if (saved) {
      notify(`${settingLabel(setting.key)} saved.`);
      onSaved();
    }
  }

  const label = (
    <>
      {settingLabel(setting.key)}{' '}
      <span className="ml-1 align-middle">
        <Badge tone={setting.overridden ? 'info' : 'neutral'}>{setting.overridden ? 'Set here' : 'Server default'}</Badge>
      </span>
    </>
  );

  return (
    <form onSubmit={submit} noValidate className="grid items-start gap-3 md:grid-cols-[minmax(0,1fr)_auto]">
      <div className="min-w-0">
        {isLongText(setting.key) ? (
          <TextArea label={label} rows={3} maxLength={2000} value={value} onChange={(event) => setValue(event.target.value)} hint={setting.description} error={changed && problem ? problem : undefined} />
        ) : (
          <TextField
            label={label}
            inputMode={days ? 'numeric' : undefined}
            type={setting.key.endsWith('_url') ? 'url' : 'text'}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            hint={setting.description}
            error={changed && problem ? problem : undefined}
          />
        )}
        <ErrorNotice error={action.error} className="mt-2" />
      </div>
      <div className="flex gap-2 md:pt-6">
        <Button type="submit" variant="primary" disabled={!changed || Boolean(problem)} busy={action.pending} busyLabel="Saving…">
          Save
        </Button>
        <Button onClick={() => setValue(initial)} disabled={!changed || action.pending}>
          Reset
        </Button>
      </div>
    </form>
  );
}
