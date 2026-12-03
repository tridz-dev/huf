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
      return 'The policy definition is invalid (see the Decision Call for details).';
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
      return `The decision failed (${code}).`;
  }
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
  if (response?.latency_ms !== undefined && response?.latency_ms !== null) {
    segments.push(`${Math.round(response.latency_ms)}ms`);
  }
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
                    {result.response?.error_code && (
                      <div className="mt-1 font-mono text-xs opacity-80">{result.response.error_code}</div>
                    )}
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
                              {answer.confidence !== null && answer.confidence !== undefined && (
                                <span className="flex-none font-mono text-meta text-steel-soft">
                                  conf {(answer.confidence * 100).toFixed(0)}%
                                </span>
                              )}
                            </div>
                            <code className="text-sm text-ink">{String(answer.value)}</code>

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
                      <dd className="truncate font-mono text-ink">{result.response.identity?.provider || '-'}</dd>
                      <dt className="text-steel-soft">Deployment</dt>
                      <dd className="truncate font-mono text-ink">{result.response.identity?.deployment || '-'}</dd>
                      <dt className="text-steel-soft">Provider model</dt>
                      <dd className="truncate font-mono text-ink">
                        {result.response.identity?.provider_model_id || '-'}
                      </dd>
                      {result.response.deployment_fallback_chain?.length > 0 && (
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
                        href={`/executions/decisions/${result.decision_call}`}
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
