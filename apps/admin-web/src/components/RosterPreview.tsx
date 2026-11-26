import { useState } from 'react';
import type { RosterPreview as RosterPreviewData } from '../types/api';
import { Badge } from './Badge';
import { Button } from './Button';
import { Checkbox } from './Form';
import { Notice } from './Feedback';
import { DataTable, Td, Th } from './Table';

const ACTION_LABELS: Record<string, string> = {
  create: 'New student',
  update: 'Existing student',
  already_enrolled: 'Already on roster',
};

export interface RosterPreviewProps {
  preview: RosterPreviewData;
  fileName: string;
  onImport: () => void;
  onDiscard: () => void;
  importing?: boolean;
}

/**
 * The server's verdict on an uploaded roster file, row by row.
 *
 * Nothing is imported unless the server says the whole file is valid
 * (`can_import`). Until then the import button stays disabled and every
 * problem is listed next to the line it belongs to.
 */
export function RosterPreview({ preview, fileName, onImport, onDiscard, importing = false }: RosterPreviewProps) {
  const [onlyProblems, setOnlyProblems] = useState(false);
  const withWarnings = preview.rows.filter((row) => row.warnings.length > 0).length;
  const rows = onlyProblems ? preview.rows.filter((row) => row.errors.length > 0 || row.warnings.length > 0) : preview.rows;

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-x-6 gap-y-1 text-sm" data-testid="roster-totals">
        <p>
          File: <span className="font-medium">{fileName}</span>
        </p>
        <p>
          Rows: <span className="tabular font-medium">{preview.total}</span>
        </p>
        <p>
          Valid: <span className="tabular font-medium">{preview.valid}</span>
        </p>
        <p>
          With errors: <span className="tabular font-medium">{preview.invalid}</span>
        </p>
        <p>
          With warnings: <span className="tabular font-medium">{withWarnings}</span>
        </p>
        <p>Groups: {preview.groups.length > 0 ? preview.groups.join(', ') : 'none'}</p>
      </div>

      {preview.can_import ? (
        <Notice tone="success" role="status" title="The file is valid" className="mb-3">
          {preview.total} {preview.total === 1 ? 'student' : 'students'} will be imported. Nothing has been saved yet.
        </Notice>
      ) : (
        <Notice tone="danger" role="alert" title="The file cannot be imported" className="mb-3">
          {preview.total === 0
            ? 'It contains no students.'
            : `${preview.invalid} ${preview.invalid === 1 ? 'row has' : 'rows have'} errors. Correct the file and upload it again. Nothing has been saved.`}
        </Notice>
      )}

      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <Checkbox label="Show only rows with errors or warnings" checked={onlyProblems} onChange={(event) => setOnlyProblems(event.target.checked)} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={onDiscard} disabled={importing}>
            Discard
          </Button>
          <Button variant="primary" onClick={onImport} disabled={!preview.can_import} busy={importing} busyLabel="Importing…">
            Import {preview.total} {preview.total === 1 ? 'student' : 'students'}
          </Button>
        </div>
      </div>

      <DataTable caption="Roster file preview" className="max-h-[32rem] overflow-y-auto">
        <thead>
          <tr>
            <Th>Line</Th>
            <Th>Result</Th>
            <Th>Roll number</Th>
            <Th>Name</Th>
            <Th>Email</Th>
            <Th>Group</Th>
            <Th>Section</Th>
            <Th>Extra time</Th>
            <Th>Action</Th>
            <Th>Problems</Th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <Td colSpan={10} className="text-ink-muted">
                No rows have errors or warnings.
              </Td>
            </tr>
          ) : (
            rows.map((row) => {
              const failed = row.errors.length > 0;
              return (
                <tr key={row.line} className={failed ? 'bg-danger-bg/40' : undefined}>
                  <Td className="tabular">{row.line}</Td>
                  <Td>
                    {failed ? <Badge tone="danger">Error</Badge> : row.warnings.length > 0 ? <Badge tone="warning">Warning</Badge> : <Badge tone="success">Valid</Badge>}
                  </Td>
                  <Td>{row.roll_number || '—'}</Td>
                  <Td>{row.name || '—'}</Td>
                  <Td>{row.email || '—'}</Td>
                  <Td>{row.group || '—'}</Td>
                  <Td>{row.section || '—'}</Td>
                  <Td className="tabular">{row.extra_time_minutes ? `${row.extra_time_minutes} min` : '—'}</Td>
                  <Td>{ACTION_LABELS[row.action] ?? row.action}</Td>
                  <Td>
                    {row.errors.length === 0 && row.warnings.length === 0 ? (
                      <span className="text-ink-muted">None</span>
                    ) : (
                      <ul className="space-y-0.5">
                        {row.errors.map((message, index) => (
                          <li key={`e${index}`} className="font-medium text-danger-fg">
                            Error: {message}
                          </li>
                        ))}
                        {row.warnings.map((message, index) => (
                          <li key={`w${index}`} className="text-warning-fg">
                            Warning: {message}
                          </li>
                        ))}
                      </ul>
                    )}
                  </Td>
                </tr>
              );
            })
          )}
        </tbody>
      </DataTable>
    </div>
  );
}
