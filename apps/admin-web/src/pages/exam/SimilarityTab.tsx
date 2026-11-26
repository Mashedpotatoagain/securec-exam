import { useState, type FormEvent } from 'react';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { CodeView } from '../../components/CodeView';
import { EmptyState, ErrorNotice, Loading, Notice, ResourceView } from '../../components/Feedback';
import { SelectField, TextField } from '../../components/Form';
import { Section } from '../../components/Layout';
import { DataTable, Td, Th } from '../../components/Table';
import { useToast } from '../../components/Toast';
import { useAction } from '../../hooks/useAction';
import { useResource } from '../../hooks/useResource';
import { formatDateTime, formatPercent } from '../../lib/format';
import { describeRange, regionPairs, regionsFor } from '../../lib/lines';
import { backend } from '../../services/api';
import type { Question, SimilarityPair, SimilarityReport, SubmissionFile } from '../../types/api';
import { useExam } from './ExamLayout';

/** Shown on every view of this tab: a score is where to look, never what happened. */
function StandingNotice() {
  return (
    <Notice tone="warning" title="Similarity scores are candidates for human review, not findings">
      A high score means two programs share structure. Short tasks, common idioms and shared starter code all produce similar programs honestly. Read both
      submissions, consider the question, and follow your institution's procedure before drawing any conclusion. No penalty follows from a score.
    </Notice>
  );
}

interface Comparison {
  pair: SimilarityPair;
  a: SubmissionFile;
  b: SubmissionFile;
}

/** The matching regions as pairs: which lines of the first program correspond to which lines of the second. */
function RegionList({ comparison }: { comparison: Comparison }) {
  const pairs = regionPairs(comparison.pair.regions);
  if (pairs.length === 0) return null;
  return (
    <DataTable caption="Corresponding regions" className="mt-3 max-h-56 overflow-y-auto">
      <thead>
        <tr>
          <Th>Region</Th>
          <Th>Lines of {comparison.pair.roll_a}</Th>
          <Th>Correspond to lines of {comparison.pair.roll_b}</Th>
        </tr>
      </thead>
      <tbody>
        {pairs.map((pair) => (
          <tr key={pair.number}>
            <Td className="tabular">{pair.number}</Td>
            <Td className="tabular">{describeRange(pair.a)}</Td>
            <Td className="tabular">{describeRange(pair.b)}</Td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}

export function SimilarityTab() {
  const { exam } = useExam();
  const notify = useToast();
  const questions = useResource((signal) => backend.listQuestions(exam.id, signal), [exam.id]);
  const reports = useResource((signal) => backend.listSimilarity(exam.id, signal), [exam.id]);
  const run = useAction();
  const open = useAction();
  const compare = useAction();
  const [questionId, setQuestionId] = useState('');
  const [threshold, setThreshold] = useState('50');
  const [report, setReport] = useState<SimilarityReport | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [touched, setTouched] = useState(false);

  const thresholdValue = Number(threshold);
  const thresholdProblem = !Number.isFinite(thresholdValue) || thresholdValue < 10 || thresholdValue > 100 ? 'Enter a percentage from 10 to 100.' : '';
  const questionTitle = (id: string) => {
    const list: Question[] = questions.data ?? [];
    const index = list.findIndex((question) => question.id === id);
    return index >= 0 ? `Question ${index + 1}. ${list[index]!.title}` : 'A question that no longer exists';
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!questionId || thresholdProblem) return;
    const result = await run.run(() => backend.runSimilarity(exam.id, questionId, thresholdValue / 100));
    if (result) {
      setReport(result);
      setComparison(null);
      reports.reload();
      notify(`Analysis finished: ${result.pair_count} candidate ${result.pair_count === 1 ? 'pair' : 'pairs'}.`);
    }
  }

  async function openReport(reportId: string) {
    const result = await open.run(() => backend.getSimilarity(reportId));
    if (result) {
      setReport(result);
      setComparison(null);
    }
  }

  // Loading the two files is an audited view of each, so it happens only on this click.
  async function comparePair(pair: SimilarityPair) {
    setComparison(null);
    const result = await compare.run(async () => {
      const [a, b] = await Promise.all([backend.viewSubmissionFile(pair.file_a_id), backend.viewSubmissionFile(pair.file_b_id)]);
      return { pair, a, b };
    });
    if (result) setComparison(result);
  }

  return (
    <div className="space-y-4">
      <StandingNotice />

      <Section title="Run an analysis" description="Compares the current submissions for one question, ignoring comments, layout, identifier names and the starter code.">
        <form onSubmit={submit} noValidate className="grid items-start gap-3 sm:grid-cols-[minmax(0,1fr)_12rem_auto]">
          <SelectField
            label="Question"
            required
            value={questionId}
            onChange={(event) => setQuestionId(event.target.value)}
            placeholder={questions.loading ? 'Loading questions…' : 'Choose a question'}
            options={(questions.data ?? []).map((question, index) => ({ value: question.id, label: `Question ${index + 1}. ${question.title}` }))}
            error={touched && !questionId ? 'Choose a question.' : undefined}
          />
          <TextField
            label="Report pairs scoring at least (%)"
            inputMode="numeric"
            value={threshold}
            onChange={(event) => setThreshold(event.target.value)}
            error={touched && thresholdProblem ? thresholdProblem : undefined}
          />
          <div className="sm:pt-6">
            <Button type="submit" variant="primary" busy={run.pending} busyLabel="Analysing…">
              Run analysis
            </Button>
          </div>
        </form>
        <ErrorNotice error={questions.error} onRetry={questions.reload} className="mt-3" />
        <ErrorNotice error={run.error} className="mt-3" />
      </Section>

      <Section title="Reports">
        <ErrorNotice error={open.error} className="mb-3" />
        <ResourceView resource={reports} label="Loading reports…">
          {(list) =>
            list.length === 0 ? (
              <EmptyState title="No analysis has been run for this examination" />
            ) : (
              <DataTable caption="Similarity reports">
                <thead>
                  <tr>
                    <Th>Run at</Th>
                    <Th>Question</Th>
                    <Th>Submissions compared</Th>
                    <Th>Candidate pairs</Th>
                    <Th>Threshold</Th>
                    <Th>Actions</Th>
                  </tr>
                </thead>
                <tbody>
                  {list.map((item) => (
                    <tr key={item.id} className={report?.id === item.id ? 'bg-info-bg/50' : 'hover:bg-raised'}>
                      <Td className="tabular whitespace-nowrap">{formatDateTime(item.created_at)}</Td>
                      <Td>{questionTitle(item.question_id)}</Td>
                      <Td className="tabular">{item.submission_count}</Td>
                      <Td className="tabular">{item.pair_count}</Td>
                      <Td className="tabular">{formatPercent(item.params?.threshold)}</Td>
                      <Td>
                        <Button size="sm" variant="quiet" onClick={() => void openReport(item.id)} disabled={open.pending} aria-label={`Open the report run at ${formatDateTime(item.created_at)}`}>
                          {report?.id === item.id ? 'Showing' : 'Open'}
                        </Button>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )
          }
        </ResourceView>
      </Section>

      {report ? (
        <Section title={`Candidate pairs: ${questionTitle(report.question_id)}`} description={report.notes ?? undefined}>
          {(report.pairs ?? []).length === 0 ? (
            <EmptyState title="No pair reached the threshold">
              {report.submission_count} {report.submission_count === 1 ? 'submission was' : 'submissions were'} compared.
            </EmptyState>
          ) : (
            <DataTable caption="Candidate pairs for review">
              <thead>
                <tr>
                  <Th>First student</Th>
                  <Th>Second student</Th>
                  <Th>Score</Th>
                  <Th>Reliability</Th>
                  <Th>Matching regions</Th>
                  <Th>Actions</Th>
                </tr>
              </thead>
              <tbody>
                {(report.pairs ?? []).map((pair) => (
                  <tr key={pair.id} className={comparison?.pair.id === pair.id ? 'bg-info-bg/50' : 'hover:bg-raised'}>
                    <Td className="font-medium">{pair.roll_a}</Td>
                    <Td className="font-medium">{pair.roll_b}</Td>
                    <Td className="tabular">{formatPercent(pair.score)}</Td>
                    <Td>
                      {pair.reliable ? <Badge tone="info">Enough code to compare</Badge> : <Badge tone="warning">Unreliable: a program is very short</Badge>}
                    </Td>
                    <Td className="tabular">{pair.regions.length}</Td>
                    <Td>
                      <Button size="sm" variant="quiet" onClick={() => void comparePair(pair)} disabled={compare.pending} aria-label={`Compare ${pair.roll_a} with ${pair.roll_b} side by side`}>
                        Compare side by side
                      </Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          )}
          <p className="mt-2 text-xs text-ink-muted">Opening a comparison loads both students' files. Each view is recorded in the audit log.</p>
          <ErrorNotice error={compare.error} className="mt-3" />
          {compare.pending ? <Loading label="Loading both files…" /> : null}
        </Section>
      ) : null}

      {comparison ? (
        <Section
          title={`${comparison.pair.roll_a} and ${comparison.pair.roll_b}: ${formatPercent(comparison.pair.score)} similar`}
          description="Each matching region pairs a block of lines in the first program with the block it corresponds to in the second. The regions are listed below and marked in both listings. A region shows where to read; it does not show that anything was copied."
          actions={
            <Button size="sm" onClick={() => setComparison(null)}>
              Close comparison
            </Button>
          }
        >
          <StandingNotice />
          {!comparison.pair.reliable ? (
            <Notice tone="warning" title="This score is unreliable" className="mt-3">
              At least one of the programs is too short for a meaningful comparison.
            </Notice>
          ) : null}
          <RegionList comparison={comparison} />
          <div className="mt-3 grid gap-4 xl:grid-cols-2">
            {(['a', 'b'] as const).map((side) => {
              const file = comparison[side];
              return (
                <div key={side} className="min-w-0">
                  <h3 className="mb-1 text-sm font-semibold">
                    {file.student.roll_number} {'·'} {file.student.name}
                  </h3>
                  <p className="mb-1 text-xs text-ink-muted">
                    {file.question} {file.question_title} {'·'} submitted {formatDateTime(file.submitted_at)}
                  </p>
                  <CodeView
                    source={file.source}
                    label={`${file.student.roll_number}, ${file.question}`}
                    highlight={regionsFor(comparison.pair.regions, side)}
                    highlightLabel="Matching lines"
                    maxHeightClass="max-h-[36rem]"
                  />
                </div>
              );
            })}
          </div>
        </Section>
      ) : null}
    </div>
  );
}
