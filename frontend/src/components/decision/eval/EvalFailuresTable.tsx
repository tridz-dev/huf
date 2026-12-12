import { Fragment, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ExternalLink } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { NativeSelect } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { EvalRun, EvalResultRow } from '@/services/decision/decisionEvalApi';
import { describeAnswer, presentAnswer, type AnswerLike } from '@/components/decision/DecisionResultPanel';
import { summarizeObject } from './evalFormat';

/**
 * The answer a case got for one question, read through the shared presentAnswer helper so a
 * 50% judge answer says "Undecided" here too instead of the scorer's thresholded "true".
 * Uses the raw stored answer when present; falls back to the scored value.
 */
function shownAnswer(
  row: { answer?: Record<string, unknown> },
  question: string,
  scored: { kind?: string; actual?: unknown; confidence?: number | null },
): (AnswerLike & { label: string }) | null {
  const raw = row.answer?.[question] as { value?: unknown; confidence?: number | null } | undefined;
  const source: AnswerLike | null =
    raw && raw.value !== undefined && raw.value !== null
      ? { kind: scored.kind, value: raw.value, confidence: raw.confidence ?? null }
      : scored.actual !== null && scored.actual !== undefined
        ? { kind: scored.kind === 'judge' ? undefined : scored.kind, value: scored.actual, confidence: null }
        : null;
  return source ? { ...source, label: presentAnswer(source).label } : null;
}

type Kind = 'wrong' | 'undecided' | 'error';

interface EvalFailuresTableProps {
  run: EvalRun;
}

/** The label comes from the backend (one classifier shared with the metrics); the UI only renders it. */
function kindOf(row: EvalResultRow): Kind | null {
  return row.failure_kind ?? null;
}

const KIND_PILL: Record<Kind, 'pill-warning' | 'pill-neutral' | 'pill-danger'> = {
  wrong: 'pill-warning',
  undecided: 'pill-neutral',
  error: 'pill-danger',
};
const KIND_LABEL: Record<Kind, string> = { wrong: 'Wrong answer', undecided: 'Undecided', error: 'Error' };

/**
 * The questions a row's Expected and Answered cells talk about: the one picked in the Question
 * filter, otherwise only the questions this case got wrong, otherwise all of them (the row is a
 * failure for a reason that is not one question, such as an error). The row detail lists every question.
 */
export function failingQuestions(perQuestion: EvalResultRow['per_question'], picked: string): string[] {
  if (picked !== 'all' && perQuestion[picked]) return [picked];
  const missed = Object.entries(perQuestion).filter(([, v]) => !v.correct).map(([q]) => q);
  return missed.length > 0 ? missed : Object.keys(perQuestion);
}

/** Every case a deployment got wrong, with expected against answered, filterable. */
export function EvalFailuresTable({ run }: EvalFailuresTableProps) {
  const [kind, setKind] = useState<'all' | Kind>('all');
  const [deployment, setDeployment] = useState('all');
  const [question, setQuestion] = useState('all');
  const [tag, setTag] = useState('all');
  const [open, setOpen] = useState<string | null>(null);

  const questions = useMemo(
    () => Array.from(new Set(run.results.flatMap((r) => Object.keys(r.per_question)))).sort(),
    [run.results]
  );
  const tags = useMemo(
    () =>
      Array.from(
        new Set(run.cases.flatMap((c) => (c.tags || '').split(',').map((t) => t.trim()).filter(Boolean)))
      ).sort(),
    [run.cases]
  );

  const failures = useMemo(
    () =>
      run.results.filter((row) => {
        const k = kindOf(row);
        if (!k) return false;
        if (kind !== 'all' && k !== kind) return false;
        if (deployment !== 'all' && row.deployment !== deployment) return false;
        if (question !== 'all') {
          const q = row.per_question[question];
          if (!q || q.correct) return false;
        }
        if (tag !== 'all') {
          const tagList = (run.cases[row.case_idx]?.tags || '').split(',').map((t) => t.trim());
          if (!tagList.includes(tag)) return false;
        }
        return true;
      }),
    [run.results, run.cases, kind, deployment, question, tag]
  );

  return (
    <section aria-labelledby="eval-failures-heading" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 id="eval-failures-heading" className="text-body-text font-medium text-ink">
          Failures <span className="font-mono text-steel">{failures.length}</span>
        </h2>
        <div className="flex flex-wrap gap-2">
          <NativeSelect size="sm" aria-label="Failure type" value={kind} onChange={(e) => setKind(e.target.value as 'all' | Kind)}>
            <option value="all">All failures</option>
            <option value="wrong">Wrong answer</option>
            <option value="undecided">Undecided</option>
            <option value="error">Error</option>
          </NativeSelect>
          <NativeSelect size="sm" aria-label="Deployment" value={deployment} onChange={(e) => setDeployment(e.target.value)}>
            <option value="all">All deployments</option>
            {run.deployments.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </NativeSelect>
          {questions.length > 1 && (
            <NativeSelect size="sm" aria-label="Question" value={question} onChange={(e) => setQuestion(e.target.value)}>
              <option value="all">All questions</option>
              {questions.map((q) => (
                <option key={q} value={q}>
                  {q}
                </option>
              ))}
            </NativeSelect>
          )}
          {tags.length > 0 && (
            <NativeSelect size="sm" aria-label="Tag" value={tag} onChange={(e) => setTag(e.target.value)}>
              <option value="all">All tags</option>
              {tags.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </NativeSelect>
          )}
        </div>
      </div>

      {failures.length === 0 ? (
        <p className="rounded border border-line p-4 text-ui-text text-steel">
          {run.results.length === 0 ? 'No results yet.' : 'No failures match these filters.'}
        </p>
      ) : (
        <div className="overflow-x-auto rounded border border-line">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Case</TableHead>
                <TableHead>Deployment</TableHead>
                <TableHead>Result</TableHead>
                <TableHead>Expected</TableHead>
                <TableHead>Answered</TableHead>
                <TableHead className="text-right">Call</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {failures.map((row) => {
                const key = `${row.case_idx}:${row.deployment}`;
                const k = kindOf(row) as Kind;
                const summary = run.cases[row.case_idx];
                const shownQuestions = new Set(failingQuestions(row.per_question, question));
                const cellQuestions = Object.entries(row.per_question).filter(([q]) => shownQuestions.has(q));
                const expected = Object.fromEntries(cellQuestions.map(([q, v]) => [q, v.expected]));
                const actual = Object.fromEntries(
                  cellQuestions.map(([q, v]) => {
                    const shown = shownAnswer(row, q, v);
                    return [q, shown ? describeAnswer(shown) : '–'];
                  })
                );
                return (
                  <Fragment key={key}>
                    <TableRow
                      data-testid={`failure-${key}`}
                      className="cursor-pointer"
                      onClick={() => setOpen(open === key ? null : key)}
                    >
                      <TableCell className="font-mono">
                        <button
                          type="button"
                          className="rounded-sm underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          aria-expanded={open === key}
                          onClick={(e) => {
                            e.stopPropagation();
                            setOpen(open === key ? null : key);
                          }}
                        >
                          #{row.case_idx + 1}
                        </button>
                      </TableCell>
                      <TableCell className="font-mono">{row.deployment}</TableCell>
                      <TableCell>
                        <Badge variant={KIND_PILL[k]}>{KIND_LABEL[k]}</Badge>
                        {row.error_code && <span className="ml-2 font-mono text-meta text-steel">{row.error_code}</span>}
                      </TableCell>
                      <TableCell className="max-w-[16rem] truncate font-mono text-meta">{summarizeObject(expected)}</TableCell>
                      <TableCell
                        className="max-w-[24rem] whitespace-normal break-words font-mono text-meta"
                        title={row.outcome === 'answered' ? summarizeObject(actual, 1000) : undefined}
                        data-testid={`answered-${key}`}
                      >
                        {row.outcome === 'answered' ? summarizeObject(actual, 1000) : '–'}
                      </TableCell>
                      <TableCell className="text-right">
                        {row.decision_call ? (
                          <Link
                            to={`/executions/decisions/${row.decision_call}`}
                            className="inline-flex items-center gap-1 font-mono text-signal-ink underline-offset-4 hover:underline"
                            onClick={(e) => e.stopPropagation()}
                            aria-label={`Open decision call ${row.decision_call}`}
                          >
                            {row.decision_call}
                            <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          </Link>
                        ) : (
                          <span className="text-steel">–</span>
                        )}
                      </TableCell>
                    </TableRow>
                    {open === key && (
                      <TableRow>
                        <TableCell colSpan={6} className="bg-paper-deep">
                          <dl className="grid gap-3 text-ui-text md:grid-cols-2">
                            <div>
                              <dt className="text-meta font-medium text-steel">State</dt>
                              <dd className="mt-1 whitespace-pre-wrap break-words font-mono text-meta">
                                {JSON.stringify(summary?.state ?? {}, null, 2)}
                              </dd>
                            </div>
                            <div className="space-y-2">
                              {Object.entries(row.per_question).map(([q, v]) => (
                                <div key={q}>
                                  <dt className="text-meta font-medium text-steel">{q}</dt>
                                  <dd className="font-mono text-meta">
                                    expected {String(v.expected)} · answered{' '}
                                    {shownAnswer(row, q, v) ? describeAnswer(shownAnswer(row, q, v) as AnswerLike) : '–'}
                                  </dd>
                                </div>
                              ))}
                            </div>
                          </dl>
                        </TableCell>
                      </TableRow>
                    )}
                  </Fragment>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}
