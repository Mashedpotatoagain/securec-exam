import { useState, type FormEvent } from 'react';
import { AuditTable } from '../../components/AuditTable';
import { Button } from '../../components/Button';
import { EmptyState, ResourceView } from '../../components/Feedback';
import { SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { Pagination } from '../../components/Table';
import { useResource } from '../../hooks/useResource';
import { describeServerPage } from '../../lib/table';
import { backend } from '../../services/api';

const PAGE_SIZE = 100;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface Filters {
  action: string;
  actorId: string;
  examId: string;
}

const EMPTY: Filters = { action: '', actorId: '', examId: '' };

export function AuditLogPage() {
  const exams = useResource((signal) => backend.listExams(signal), []);
  const [draft, setDraft] = useState<Filters>(EMPTY);
  const [applied, setApplied] = useState<Filters>(EMPTY);
  const [page, setPage] = useState(1);
  const log = useResource(
    (signal) => backend.auditLog({ action: applied.action, actor_id: applied.actorId, exam_id: applied.examId, page, page_size: PAGE_SIZE }, signal),
    [applied, page],
  );
  const actorProblem = draft.actorId.trim() !== '' && !UUID.test(draft.actorId.trim()) ? 'Enter a user identifier (a UUID), or leave empty.' : '';

  function apply(event: FormEvent) {
    event.preventDefault();
    if (actorProblem) return;
    setApplied({ action: draft.action.trim(), actorId: draft.actorId.trim(), examId: draft.examId });
    setPage(1);
  }

  function clear() {
    setDraft(EMPTY);
    setApplied(EMPTY);
    setPage(1);
  }

  return (
    <Section title="Audit log" description="Every recorded action across the system, newest first. Entries cannot be edited or removed from this portal.">
      <form onSubmit={apply} noValidate className="mb-3 grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_auto]">
        <TextField
          label="Action starts with"
          value={draft.action}
          onChange={(event) => setDraft({ ...draft, action: event.target.value })}
          placeholder="For example session. or export."
          maxLength={80}
        />
        <SelectField
          label="Examination"
          value={draft.examId}
          onChange={(event) => setDraft({ ...draft, examId: event.target.value })}
          placeholder="Any examination"
          options={(exams.data ?? []).map((exam) => ({ value: exam.id, label: `${exam.course?.code ?? ''} ${exam.name}`.trim() }))}
        />
        <TextField
          label="User identifier"
          value={draft.actorId}
          onChange={(event) => setDraft({ ...draft, actorId: event.target.value })}
          placeholder="UUID of the acting user"
          hint="Shown in the By column, under each person's email. Select it there and paste it here."
          error={actorProblem || undefined}
        />
        <div className="flex gap-2 sm:pt-6">
          <Button type="submit" variant="primary">
            Apply filters
          </Button>
          <Button onClick={clear}>Clear</Button>
        </div>
      </form>

      <ResourceView resource={log} label="Loading the audit log…">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No entries match these filters" />
          ) : (
            <>
              <AuditTable entries={data.items} caption="System audit log" showExam showActorId />
              <Pagination {...describeServerPage(data.page, data.page_size, data.total, data.items.length)} onPage={setPage} noun="entries" />
            </>
          )
        }
      </ResourceView>
    </Section>
  );
}
