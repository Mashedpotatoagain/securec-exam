import { useMemo, useState } from 'react';
import { useResource, type Resource } from '../hooks/useResource';
import { matchesQuery } from '../lib/table';
import { backend } from '../services/api';
import type { RosterStudent } from '../types/api';
import { SelectField, TextField } from './Form';

const PAGE_SIZE = 1000;

/** Every student on the roster. A roster holds at most 2000 students, so this is at most two requests. */
export async function loadWholeRoster(examId: string, signal?: AbortSignal): Promise<RosterStudent[]> {
  const first = await backend.listRoster(examId, { page: 1, page_size: PAGE_SIZE }, signal);
  const students = [...first.items];
  for (let page = 2; students.length < first.total && page <= 10; page += 1) {
    const next = await backend.listRoster(examId, { page, page_size: PAGE_SIZE }, signal);
    if (next.items.length === 0) break;
    students.push(...next.items);
  }
  return students;
}

export function useRoster(examId: string, enabled = true): Resource<RosterStudent[]> {
  return useResource((signal) => loadWholeRoster(examId, signal), [examId], enabled);
}

export interface StudentPickerProps {
  students: readonly RosterStudent[];
  value: string;
  onChange: (userId: string) => void;
  label?: string;
  error?: string;
  required?: boolean;
}

/** Choose one student: type part of a name or roll number to narrow the list, then pick. */
export function StudentPicker({ students, value, onChange, label = 'Student', error, required }: StudentPickerProps) {
  const [query, setQuery] = useState('');
  const options = useMemo(() => {
    const filtered = students.filter((student) => student.user_id === value || matchesQuery(query, student.name, student.roll_number, student.email));
    return filtered.slice(0, 300).map((student) => ({
      value: student.user_id,
      label: `${student.roll_number || 'No roll number'} · ${student.name}${student.group ? ` (${student.group})` : ''}`,
    }));
  }, [students, query, value]);
  const matching = students.filter((student) => matchesQuery(query, student.name, student.roll_number, student.email)).length;

  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <TextField
        label={`Find ${label.toLowerCase()}`}
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Name, roll number or email"
        hint={
          students.length === 0
            ? 'The roster is empty.'
            : matching > 300
              ? `${matching} students match. The first 300 are listed; type more to narrow the list.`
              : `${matching} of ${students.length} students match.`
        }
      />
      <SelectField
        label={label}
        required={required}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder="Choose a student"
        options={options}
        error={error}
      />
    </div>
  );
}
