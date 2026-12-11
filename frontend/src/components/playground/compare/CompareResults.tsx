import type { DecisionAnswer, RunDecisionResult } from '@/services/decision/decisionApi';
import { AlertCircle } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { describeAnswer, formatLatency, provenanceValue } from '@/components/decision/DecisionResultPanel';

interface ResultColumnProps {
  result: RunDecisionResult;
}

export function ResultColumn({ result }: ResultColumnProps) {
  return (
    <div className="space-y-3">
      <div>
        <div className="text-xs font-medium uppercase text-steel-soft">Status</div>
        <Badge variant={result.status === 'success' ? 'default' : 'destructive'} className="text-xs">
          {result.status}
        </Badge>
      </div>

      {result.response && (
        <>
          {/* Answers summary */}
          <div>
            <div className="mb-1 text-xs font-medium uppercase text-steel-soft">Answers</div>
            <div className="space-y-1">
              {Object.entries(result.response.answers).map(([qid, answer]: [string, DecisionAnswer]) => (
                <div key={qid} className="text-xs">
                  <div className="font-mono text-ink">{qid}</div>
                  <div className="flex items-center gap-1">
                    <code className="text-xs text-steel">{describeAnswer(answer)}</code>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Deployment info */}
          <div>
            <div className="mb-1 text-xs font-medium uppercase text-steel-soft">Deployment</div>
            <div className="font-mono text-xs text-steel">{deploymentOf(result)}</div>
          </div>

          {/* Metrics */}
          <div>
            <div className="mb-1 text-xs font-medium uppercase text-steel-soft">Metrics</div>
            <div className="space-y-1 font-mono text-xs">
              <div className="flex justify-between">
                <span className="text-steel-soft">Latency:</span>
                <span className="text-ink">{formatLatency(result.response.latency_ms) ?? 'Not reported'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-steel-soft">Tokens:</span>
                <span className="text-ink">
                  {(result.response.usage?.input_tokens || 0) + (result.response.usage?.output_tokens || 0)}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-steel-soft">Cost:</span>
                <span className="text-ink">${(result.response.usage?.cost || 0).toFixed(6)}</span>
              </div>
            </div>
          </div>
        </>
      )}

      {result.status !== 'success' && (
        <Alert variant="destructive" className="mt-2">
          <AlertCircle className="h-3 w-3" />
          <AlertDescription className="text-xs">
            {result.response?.error_code ? `Error: ${result.response.error_code}` : `Status: ${result.status}`}
          </AlertDescription>
        </Alert>
      )}
    </div>
  );
}

interface MetricsComparisonProps {
  result1: RunDecisionResult;
  result2: RunDecisionResult;
}

const deploymentOf = (r: RunDecisionResult) =>
  provenanceValue(r.response?.identity?.deployment, r.response?.deployment_fallback_chain?.[0]);
const sideLabel = (r: RunDecisionResult, fallback: string) =>
  r.response?.identity?.deployment || r.response?.deployment_fallback_chain?.[0] || fallback;

export function MetricsComparison({ result1, result2 }: MetricsComparisonProps) {
  const latency1 = result1.response?.latency_ms || 0;
  const latency2 = result2.response?.latency_ms || 0;
  const tokens1 = (result1.response?.usage?.input_tokens || 0) + (result1.response?.usage?.output_tokens || 0);
  const tokens2 = (result2.response?.usage?.input_tokens || 0) + (result2.response?.usage?.output_tokens || 0);
  const cost1 = result1.response?.usage?.cost || 0;
  const cost2 = result2.response?.usage?.cost || 0;

  const getDelta = (val1: number, val2: number, isLower: boolean = true): string => {
    if (val1 === val2 || val1 === 0) return '—';
    const delta = ((val2 - val1) / val1 * 100).toFixed(0);
    const sign = val2 > val1 ? '+' : '';
    const isWorse = isLower ? val2 > val1 : val2 < val1;
    return `${sign}${delta}% ${isWorse ? '⬆' : '⬇'}`;
  };

  return (
    <div className="space-y-2 font-mono text-xs">
      <div className="grid grid-cols-3 gap-2 rounded bg-canvas p-2">
        <div className="text-steel-soft">Metric</div>
        <div className="truncate text-steel-soft">{sideLabel(result1, 'Left')}</div>
        <div className="truncate text-steel-soft">{sideLabel(result2, 'Right')}</div>
      </div>

      <div className="grid grid-cols-3 gap-2 border-t border-line pt-2">
        <div className="text-steel-soft">Latency (ms)</div>
        <div className="text-ink">{Math.round(latency1)}</div>
        <div className="text-ink">
          {Math.round(latency2)}
          <div className="text-xs text-steel-soft">{getDelta(latency1, latency2, true)}</div>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2">
        <div className="text-steel-soft">Tokens</div>
        <div className="text-ink">{tokens1}</div>
        <div className="text-ink">
          {tokens2}
          <div className="text-xs text-steel-soft">{getDelta(tokens1, tokens2, true)}</div>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2">
        <div className="text-steel-soft">Cost</div>
        <div className="text-ink">${cost1.toFixed(6)}</div>
        <div className="text-ink">
          ${cost2.toFixed(6)}
          <div className="text-xs text-steel-soft">{getDelta(cost1, cost2, true)}</div>
        </div>
      </div>
    </div>
  );
}
