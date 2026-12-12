import type { ReactNode } from 'react';
import { ArrowUpRight } from 'lucide-react';
import { Progress } from '@/components/ui/progress';
import { StatusDot } from '@/components/dashboard';
import type { RunDecisionResult, DecisionAnswer } from '@/services/decision/decisionApi';
import { cn } from '@/lib/utils';

/**
 * Plain-language description for a `huf.ai.decision.errors.DecisionErrorCode` value, so a
 * failed run says what actually happened instead of a bare status badge. Descriptions state
 * only what the backend guarantees about each code (see errors.py) -- no invented specifics
 * about the caller's own data.
 */
export function describeDecisionErrorCode(code: string): string {
  switch (code) {
    case 'DECISION_PROVIDER_UNAVAILABLE':
      return 'The provider could not be reached (no working deployment, or the connection failed).';
    case 'DECISION_AUTHENTICATION_FAILED':
      return "The provider rejected the request's credentials.";
    case 'DECISION_TIMEOUT':
      return 'The provider did not respond within the latency budget.';
    case 'DECISION_RATE_LIMITED':
      return 'The provider rate-limited this request.';
    case 'DECISION_INVALID_RESPONSE':
      return "The provider's response could not be parsed into a decision answer.";
    case 'DECISION_UNSUPPORTED_CAPABILITY':
      return "This deployment doesn't support a capability the policy needs (e.g. probabilities or confidence).";
    case 'DECISION_POLICY_INVALID':
      return 'This policy cannot run because its setup is incomplete or inconsistent. Open the policy, fix the highlighted question or candidates, then publish a new version.';
    case 'DECISION_STATE_TOO_LARGE':
      return "The state is larger than the model's or policy's limit.";
    case 'DECISION_CANDIDATE_INVALID':
      return "The candidates don't match what this question or policy expects.";
    case 'DECISION_LOW_CONFIDENCE':
      return 'The answer came back below the minimum confidence threshold.';
    case 'DECISION_NO_MATCH':
      return 'No candidate matched.';
    case 'DECISION_UNSUPPORTED_MODALITY':
      return "The state includes a modality this backend doesn't accept.";
    case 'DECISION_CANDIDATE_LIMIT_EXCEEDED':
      return 'More candidates were supplied than the policy allows.';
    case 'DECISION_THROUGHPUT_BUDGET_EXHAUSTED':
      return "This deployment's throughput budget is exhausted right now.";
    case 'DECISION_BACKEND_NOT_REGISTERED':
      return "The family's adapter isn't registered on this site.";
    case 'DECISION_FAILED':
      return 'The decision failed for an internal reason that is not shown here to avoid leaking provider details.';
    default:
      return 'The decision did not complete. Try again, or check the policy and its models.';
  }
}

/**
 * One reading of a decision answer, shared by the Playground result, the Decision Call detail
 * and the flow run trace so the same answer never reads three different ways.
 *
 * Semantics:
 * - `label` is the answer in plain words ("Yes", "No", "Undecided", an option id, ...).
 * - `likelihood` is the probability a judge question reports for "yes" (null for other kinds).
 * - `confidence` is how sure the model says it is, 0 to 1; null when the model reported none.
 *   It is never invented: an unreported confidence is not shown as 0%.
 */
export interface AnswerLike {
  kind?: string | null;
  value: unknown;
  confidence?: number | null;
}

export interface PresentedAnswer {
  label: string;
  likelihood: number | null;
  confidence: number | null;
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** Judge answers carry a numeric yes-probability; other kinds never have a bare number. */
function isJudge(answer: AnswerLike): boolean {
  if (answer.kind) return answer.kind === 'judge' && isNum(answer.value);
  return isNum(answer.value) && answer.value >= 0 && answer.value <= 1;
}

export function presentAnswer(answer: AnswerLike): PresentedAnswer {
  const confidence = isNum(answer.confidence) ? answer.confidence : null;
  const raw = answer.value;
  if (isJudge(answer)) {
    const p = raw as number;
    return { label: p > 0.5 ? 'Yes' : p < 0.5 ? 'No' : 'Undecided', likelihood: p, confidence };
  }
  let label: string;
  if (typeof raw === 'boolean') label = raw ? 'Yes' : 'No';
  else if (raw !== null && typeof raw === 'object') label = JSON.stringify(raw);
  else label = String(raw ?? '');
  return { label, likelihood: null, confidence };
}

export const formatPercent = (fraction: number): string => `${Math.round(fraction * 100)}%`;

/**
 * The one wording for confidence on every surface. Confidence is whatever the backend reported
 * for that answer (stored with the Decision Call); it is never derived from a judge probability,
 * and an unreported one is said so instead of reading as 0%.
 */
export function confidencePhrase(confidence: number | null): string {
  return confidence === null ? 'confidence not reported' : `${formatPercent(confidence)} confident`;
}

/** The probability and confidence notes of one answer, e.g. "50% likely yes, 100% confident". */
export function answerNotes(answer: AnswerLike): string {
  const p = presentAnswer(answer);
  const notes: string[] = [];
  if (p.likelihood !== null) notes.push(`${formatPercent(p.likelihood)} likely yes`);
  notes.push(confidencePhrase(p.confidence));
  return notes.join(', ');
}

/** Compact one-line reading, e.g. "Undecided (50% likely yes, 100% confident)". */
export function describeAnswer(answer: AnswerLike): string {
  return `${presentAnswer(answer).label} (${answerNotes(answer)})`;
}

/** Latency in whole milliseconds, or one decimal under 10 ms; null when unknown. */
export function formatLatency(ms: number | null | undefined): string | null {
  if (!isNum(ms)) return null;
  return ms < 10 ? `${(Math.round(ms * 10) / 10).toString()} ms` : `${Math.round(ms)} ms`;
}

/** A blank or `{}` state gives the model nothing to decide on. */
export function isEmptyState(state: string): boolean {
  const t = state.trim();
  return t === '' || t === '{}' || t === 'null';
}

export const EMPTY_STATE_MESSAGE = 'Add a state first. The policy needs some input to decide on.';

/** A declared limit of 0 (or none) means "not declared", never "zero bytes allowed". Undefined keeps the 8000 default. */
export function effectiveStateLimit(declared: number | null | undefined): number | null {
  if (declared === undefined) return 8000;
  return declared !== null && declared > 0 ? declared : null;
}

/** Bordered panel with the same eyebrow header as the Prompt / Response panels. */
export function Panel({
  title,
  aside,
  className,
  children,
}: {
  title: string;
  aside?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn('flex min-h-[260px] min-w-0 flex-col rounded border border-line bg-panel', className)}>
      <div className="flex items-center justify-between gap-3 border-b border-line px-3.5 py-2.5">
        <span className="flex-none font-mono text-eyebrow font-medium uppercase text-steel">{title}</span>
        {aside}
      </div>
      {children}
    </div>
  );
}

/** Plain-language reading of one answer; a judge answer is a yes-probability, not a bare number. */
export function formatAnswerValue(answer: Pick<DecisionAnswer, 'kind' | 'value'>): { text: string; hint?: string } {
  const shown = presentAnswer(answer);
  return shown.likelihood === null
    ? { text: shown.label }
    : { text: shown.label, hint: `${formatPercent(shown.likelihood)} likely yes` };
}

/** Provenance label that falls back to related fields instead of an empty dash. */
export function provenanceValue(...candidates: Array<string | null | undefined>): string {
  return candidates.find((c) => typeof c === 'string' && c.trim() !== '') ?? 'Not reported by this model';
}

function Eyebrow({ children }: { children: ReactNode }) {
  return <div className="mb-1 font-mono text-meta uppercase text-steel-soft">{children}</div>;
}

function ResultReadout({ running, result }: { running: boolean; result: RunDecisionResult | null }) {
  if (running) {
    return (
      <span className="flex items-center gap-1.5 font-mono text-meta text-steel">
        <StatusDot variant="run" />
        running
      </span>
    );
  }
  if (!result) return null;
  const ok = result.status === 'success';
  const segments: string[] = [result.status];
  const response = result.response;
  const latency = formatLatency(response?.latency_ms);
  if (latency) segments.push(latency.replace(' ms', 'ms'));
  const tokens = (response?.usage?.input_tokens || 0) + (response?.usage?.output_tokens || 0);
  if (tokens > 0) segments.push(`${tokens} tok`);
  if (response?.usage?.cost) segments.push(`$${response.usage.cost.toFixed(6)}`);
  return (
    <span className="flex min-w-0 items-center gap-1.5 font-mono text-meta">
      <StatusDot variant={ok ? 'ok' : 'fail'} />
      <span className={cn('truncate', ok ? 'text-steel' : 'text-signal-ink')}>{segments.join(' · ')}</span>
    </span>
  );
}

/** The "Result" panel: answers, provider details and the link to the stored decision call. */
export function DecisionResultPanel({
  running,
  result,
  isAdmin,
}: {
  running: boolean;
  result: RunDecisionResult | null;
  isAdmin: boolean;
}) {
  const resultLoading = running;
  return (
    <Panel title="Result" className="h-full" aside={<ResultReadout running={resultLoading} result={result} />}>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {!result ? (
              <p className="px-3.5 py-3 text-ui-text text-steel-soft">
                {resultLoading ? 'Running…' : 'Run a decision to see the answers here.'}
              </p>
            ) : (
              <div className="divide-y divide-line">
                {result.status !== 'success' && (
                  <div className="px-3.5 py-3 text-micro text-signal-ink">
                    <div className="font-medium">
                      {result.response?.error_code
                        ? describeDecisionErrorCode(result.response.error_code)
                        : `The decision did not complete (status: ${result.status}).`}
                    </div>
                    {result.fallback_action && (
                      <div className="mt-1 text-xs">Fallback applied: {result.fallback_action}</div>
                    )}
                  </div>
                )}

                {result.response && (
                  <>
                    {Object.keys(result.response.answers || {}).length > 0 && (
                      <div className="space-y-2 px-3.5 py-3">
                        <Eyebrow>Answers</Eyebrow>
                        {Object.entries(result.response.answers).map(([qid, answer]: [string, DecisionAnswer]) => (
                          <div key={qid} className="rounded bg-canvas px-2.5 py-2">
                            <div className="flex items-baseline justify-between gap-2">
                              <span className="truncate font-mono text-xs text-steel">{qid}</span>
                              <span className="flex-none font-mono text-meta text-steel-soft" data-testid={`result-confidence-${qid}`}>
                                {confidencePhrase(presentAnswer(answer).confidence)}
                              </span>
                            </div>
                            {(() => {
                              const shown = formatAnswerValue(answer);
                              return (
                                <div className="flex items-baseline gap-2">
                                  <code className="text-sm text-ink">{shown.text}</code>
                                  {shown.hint && <span className="text-xs text-steel-soft">{shown.hint}</span>}
                                </div>
                              );
                            })()}

                            {answer.probabilities && Object.entries(answer.probabilities).length > 0 && (
                              <div className="mt-1.5 space-y-1">
                                {Object.entries(answer.probabilities).map(([option, prob]) => (
                                  <div key={option} className="flex items-center justify-between gap-2 text-xs">
                                    <span className="truncate text-steel">{option}</span>
                                    <div className="flex flex-none items-center gap-1">
                                      <Progress value={(prob as number) * 100} className="h-1.5 w-20 bg-line" />
                                      <span className="w-8 text-right font-mono text-steel-soft">
                                        {((prob as number) * 100).toFixed(0)}%
                                      </span>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 px-3.5 py-3 text-xs">
                      {result.response.gate_result && (
                        <>
                          <dt className="text-steel-soft">Gate</dt>
                          <dd className="font-mono text-ink">{result.response.gate_result}</dd>
                        </>
                      )}
                      <dt className="text-steel-soft">Provider</dt>
                      <dd className="truncate font-mono text-ink">{provenanceValue(result.response.identity?.provider, result.response.backend_adapter)}</dd>
                      <dt className="text-steel-soft">Deployment</dt>
                      <dd className="truncate font-mono text-ink">{provenanceValue(result.response.identity?.deployment, result.response.deployment_fallback_chain?.[0])}</dd>
                      <dt className="text-steel-soft">Provider model</dt>
                      <dd className="truncate font-mono text-ink">
                        {provenanceValue(result.response.identity?.provider_model_id, result.response.resolved_model)}
                      </dd>
                      {result.response.deployment_fallback_count > 0 && result.response.deployment_fallback_chain?.length > 0 && (
                        <>
                          <dt className="text-steel-soft">Failover</dt>
                          <dd className="font-mono text-steel">
                            {result.response.deployment_fallback_chain.join(' → ')}
                            <span className="text-steel-soft">
                              {' '}({result.response.deployment_fallback_count} fallbacks)
                            </span>
                          </dd>
                        </>
                      )}
                    </dl>
                  </>
                )}

                {(result.decision_call || (isAdmin && result.response)) && (
                  <div className="space-y-2 px-3.5 py-2.5">
                    {result.decision_call && (
                      <a
                        href={`/huf/executions/decisions/${result.decision_call}`}
                        className="inline-flex items-center gap-1 font-mono text-xs text-steel hover:text-ink"
                      >
                        Decision Call {result.decision_call}
                        <ArrowUpRight className="h-3 w-3" />
                      </a>
                    )}
                    {isAdmin && result.response && (
                      <details>
                        <summary className="cursor-pointer font-mono text-meta uppercase text-steel-soft hover:text-steel">
                          Raw response
                        </summary>
                        <pre className="mt-2 overflow-x-auto rounded bg-canvas p-2 font-mono text-xs text-steel-soft">
                          {JSON.stringify(result.response, null, 2)}
                        </pre>
                      </details>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
    </Panel>
  );
}
