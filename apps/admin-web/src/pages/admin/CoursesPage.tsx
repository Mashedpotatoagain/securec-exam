import { useId, useState, type FormEvent } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { ConfirmDialog, Modal } from '../../components/Dialog';
import { EmptyState, ErrorNotice, ResourceView } from '../../components/Feedback';
import { SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { backend } from '../../services/api';
import type { Course } from '../../types/api';

const COURSE_CODE = /^[A-Za-z0-9][A-Za-z0-9 _.-]*$/;

export function CoursesPage() {
  const notify = useToast();
  const courses = useResource((signal) => backend.listCourses(signal), []);
  const [creating, setCreating] = useState(false);
  const [assigning, setAssigning] = useState<Course | null>(null);
  const [removing, setRemoving] = useState<{ course: Course; instructor: Course['instructors'][number] } | null>(null);

  return (
    <Section
      title="Courses"
      description="An examination belongs to a course. Instructors of a course can create examinations for it and manage all of its examinations."
      actions={
        <Button variant="primary" size="sm" onClick={() => setCreating(true)}>
          Create course
        </Button>
      }
    >
      <ResourceView resource={courses} label="Loading courses…">
        {(list) =>
          list.length === 0 ? (
            <EmptyState title="No courses yet">Create a course, then assign its instructors.</EmptyState>
          ) : (
            <DataTable caption="Courses">
              <thead>
                <tr>
                  <Th>Code</Th>
                  <Th>Name</Th>
                  <Th>Semester</Th>
                  <Th>Instructors</Th>
                  <Th>Actions</Th>
                </tr>
              </thead>
              <tbody>
                {list.map((course) => (
                  <tr key={course.id} className="hover:bg-raised">
                    <Td className="font-medium whitespace-nowrap">
                      {course.code}
                      {course.is_archived ? (
                        <span className="ml-1.5">
                          <Badge tone="neutral">Archived</Badge>
                        </span>
                      ) : null}
                    </Td>
                    <Td>{course.name}</Td>
                    <Td>{course.semester || '—'}</Td>
                    <Td>
                      {course.instructors.length === 0 ? (
                        <span className="text-ink-muted">None assigned</span>
                      ) : (
                        <ul className="space-y-0.5">
                          {course.instructors.map((instructor) => (
                            <li key={instructor.id} className="flex flex-wrap items-center gap-x-2">
                              <span>
                                {instructor.name} <span className="text-ink-muted">({instructor.email})</span>
                              </span>
                              <Button
                                size="sm"
                                variant="quiet"
                                onClick={() => setRemoving({ course, instructor })}
                                aria-label={`Remove ${instructor.name} from ${course.code}`}
                              >
                                Remove
                              </Button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </Td>
                    <Td className="whitespace-nowrap">
                      <Button size="sm" variant="quiet" onClick={() => setAssigning(course)} aria-label={`Assign an instructor to ${course.code}`}>
                        Assign instructor
                      </Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )
        }
      </ResourceView>

      {creating ? <CreateCourseDialog onClose={() => setCreating(false)} onCreated={courses.reload} /> : null}
      {assigning ? <AssignInstructorDialog course={assigning} onClose={() => setAssigning(null)} onAssigned={courses.reload} /> : null}
      {removing ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => (open ? undefined : setRemoving(null))}
          title={`Remove ${removing.instructor.name} from ${removing.course.code}?`}
          description="They lose control of this course's examinations unless they created them or are assigned as co-instructor."
          confirmLabel="Remove instructor"
          variant="danger"
          onConfirm={async () => {
            await backend.removeInstructor(removing.course.id, removing.instructor.id);
            notify('Instructor removed from the course.');
            courses.reload();
          }}
        />
      ) : null}
    </Section>
  );
}

function CreateCourseDialog({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [semester, setSemester] = useState('');
  const [touched, setTouched] = useState(false);

  const problems = {
    code: COURSE_CODE.test(code.trim()) ? '' : 'Use letters, digits, spaces, dots, hyphens or underscores, starting with a letter or digit.',
    name: name.trim() ? '' : 'Enter the course name.',
  };
  const invalid = Object.values(problems).some(Boolean);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (invalid) return;
    const created = await action.run(() => backend.createCourse({ code: code.trim(), name: name.trim(), semester: semester.trim() || null }));
    if (created) {
      notify(`Course ${created.code} created.`);
      onCreated();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title="Create course"
      size="md"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Creating…">
            Create course
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <TextField
          label="Course code"
          required
          maxLength={40}
          value={code}
          onChange={(event) => setCode(event.target.value)}
          hint="For example CS101. Stored in upper case."
          error={touched ? problems.code || undefined : undefined}
        />
        <TextField label="Name" required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} error={touched ? problems.name || undefined : undefined} />
        <TextField label="Semester" maxLength={60} value={semester} onChange={(event) => setSemester(event.target.value)} hint="Optional." />
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}

function AssignInstructorDialog({ course, onClose, onAssigned }: { course: Course; onClose: () => void; onAssigned: () => void }) {
  const notify = useToast();
  const action = useAction();
  const formId = useId();
  const instructors = useResource((signal) => backend.listUsers({ role: 'instructor', page_size: 500 }, signal), []);
  const [userId, setUserId] = useState('');
  const [touched, setTouched] = useState(false);
  const already = new Set(course.instructors.map((instructor) => instructor.id));
  const options = (instructors.data?.items ?? [])
    .filter((user) => user.is_active && !already.has(user.id))
    .map((user) => ({ value: user.id, label: `${user.full_name} · ${user.email}` }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!userId) return;
    const done = await action.run(() => backend.assignInstructor(course.id, userId));
    if (done) {
      notify(`Instructor assigned to ${course.code}.`);
      onAssigned();
      onClose();
    }
  }

  return (
    <Modal
      open
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={`Assign an instructor to ${course.code}`}
      description={course.name}
      size="md"
      busy={action.pending}
      footer={
        <>
          <Button onClick={onClose} disabled={action.pending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={action.pending} busyLabel="Assigning…">
            Assign instructor
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-3">
        <ErrorNotice error={instructors.error} onRetry={instructors.reload} />
        <SelectField
          label="Instructor"
          required
          value={userId}
          onChange={(event) => setUserId(event.target.value)}
          placeholder={instructors.loading ? 'Loading instructors…' : options.length === 0 ? 'No other instructors' : 'Choose an instructor'}
          options={options}
          hint="Only active accounts with the instructor role are listed. Create the account on the Users page first."
          error={touched && !userId ? 'Choose an instructor.' : undefined}
        />
        <ErrorNotice error={action.error} />
      </form>
    </Modal>
  );
}
