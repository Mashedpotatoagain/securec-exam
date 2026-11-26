import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Notice, ResourceView } from '../../components/Feedback';
import { DescriptionList, Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useNow } from '../../hooks/useNow';
import { useResource } from '../../hooks/useResource';
import { formatRelative, humanise } from '../../lib/format';
import type { Tone } from '../../lib/labels';
import { backend } from '../../services/api';

function checkTone(value: string): Tone {
  if (value === 'ok') return 'success';
  if (value === 'not-configured') return 'neutral';
  return 'danger';
}

const yesNo = (value: boolean) => (value ? 'Yes' : 'No');

export function SystemPage() {
  const now = useNow(5000);
  const status = useResource((signal) => backend.systemStatus(signal), []);
  const readiness = useResource((signal) => backend.readiness(signal), []);

  function refresh() {
    status.reload();
    readiness.reload();
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button size="sm" onClick={refresh} busy={status.refreshing || readiness.refreshing} busyLabel="Refreshing…">
          Refresh
        </Button>
      </div>

      <Section title="Readiness" description="Whether the service can take requests right now.">
        <ResourceView resource={readiness} label="Checking readiness…">
          {(data) => (
            <>
              <p className="mb-3">
                <Badge tone={data.ready ? 'success' : 'danger'}>{data.ready ? 'Ready' : 'Not ready'}</Badge>
              </p>
              <DescriptionList
                columns={3}
                items={[
                  ...Object.entries(data.checks).map(([key, value]) => ({
                    label: humanise(key),
                    value: <Badge tone={checkTone(value)}>{humanise(value)}</Badge>,
                  })),
                  { label: 'Execution workers connected', value: data.workers },
                ]}
              />
              {data.workers === 0 ? (
                <Notice tone="warning" title="No execution worker is connected" className="mt-3">
                  Students can still write, save and submit. Compile and run requests are refused, with a message telling the student that the compile
                  service is unavailable and that their code has been saved; they are not queued. Automatic evaluation of submitted files waits until a
                  worker the server accepts is connected.
                </Notice>
              ) : null}
            </>
          )}
        </ResourceView>
      </Section>

      <ResourceView resource={status} label="Loading system status…">
        {(data) => (
          <>
            <Section title="Configuration">
              <DescriptionList
                columns={3}
                items={[
                  { label: 'Environment', value: humanise(data.environment) },
                  { label: 'Database', value: data.database },
                  { label: 'Redis configured', value: yesNo(data.redis_configured) },
                  { label: 'Institutional sign-in', value: data.oidc_enabled ? 'Enabled' : 'Not configured' },
                  { label: 'Background scheduler in this process', value: yesNo(data.scheduler_enabled) },
                ]}
              />
              {data.production_problems.length > 0 ? (
                <Notice tone="danger" role="alert" title="This configuration is not safe for production" className="mt-3">
                  <ul className="list-disc pl-5">
                    {data.production_problems.map((problem) => (
                      <li key={problem}>{problem}</li>
                    ))}
                  </ul>
                </Notice>
              ) : null}
            </Section>

            <Section
              title="Execution queue"
              description="Jobs waiting for a worker. A worker counts as available only while it is connected and its self-test has passed; in production it must also report the isolate sandbox."
            >
              <p className="mb-3 text-sm">
                Jobs waiting: <span className="tabular text-lg font-semibold">{data.queue_depth}</span>
              </p>
              {data.workers.length === 0 ? (
                <p className="text-sm text-ink-muted">No worker has ever registered with this server.</p>
              ) : (
                <DataTable caption="Execution workers">
                  <thead>
                    <tr>
                      <Th>Worker</Th>
                      <Th>State</Th>
                      <Th>Sandbox</Th>
                      <Th>Self-test</Th>
                      <Th>Last seen</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.workers.map((worker) => (
                      <tr key={worker.worker_id}>
                        <Td className="font-mono">{worker.worker_id}</Td>
                        <Td>
                          <Badge tone={worker.alive ? 'success' : 'danger'}>{worker.alive ? 'Connected' : 'Not responding'}</Badge>
                        </Td>
                        <Td>{worker.sandbox || '—'}</Td>
                        <Td>
                          {worker.selftest_passed === true ? (
                            <Badge tone="success">Passed</Badge>
                          ) : worker.selftest_passed === false ? (
                            <Badge tone="danger">Failed</Badge>
                          ) : (
                            <Badge tone="neutral">Not reported</Badge>
                          )}
                        </Td>
                        <Td className="tabular whitespace-nowrap">{formatRelative(worker.last_seen_at, now)}</Td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              )}
            </Section>
          </>
        )}
      </ResourceView>
    </div>
  );
}
