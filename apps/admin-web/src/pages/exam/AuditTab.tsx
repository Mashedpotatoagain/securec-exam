import { useState } from 'react';
import { AuditTable } from '../../components/AuditTable';
import { Button } from '../../components/Button';
import { EmptyState, ResourceView } from '../../components/Feedback';
import { Section } from '../../components/Layout';
import { Pagination } from '../../components/Table';
import { useResource } from '../../hooks/useResource';
import { describeServerPage } from '../../lib/table';
import { backend } from '../../services/api';
import { useExam } from './ExamLayout';

const PAGE_SIZE = 100;

export function AuditTab() {
  const { exam } = useExam();
  const [page, setPage] = useState(1);
  const audit = useResource((signal) => backend.examAudit(exam.id, page, PAGE_SIZE, signal), [exam.id, page]);

  return (
    <Section
      title="Audit trail"
      description="Every staff action on this examination, newest first: lifecycle changes, code and submission views, exports, reviews and session actions."
      actions={
        <Button size="sm" onClick={audit.reload} busy={audit.refreshing} busyLabel="Refreshing…">
          Refresh
        </Button>
      }
    >
      <ResourceView resource={audit} label="Loading the audit trail…">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="Nothing has been recorded yet" />
          ) : (
            <>
              <AuditTable entries={data.items} caption="Audit trail of this examination" />
              <Pagination {...describeServerPage(data.page, data.page_size, data.total, data.items.length)} onPage={setPage} noun="entries" />
            </>
          )
        }
      </ResourceView>
    </Section>
  );
}
