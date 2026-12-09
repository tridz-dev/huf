import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Loader2, RotateCcw } from 'lucide-react';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { PickSelect } from '@/components/decision/policy/PickSelect';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { formatAnswerValue } from '@/components/decision/DecisionResultPanel';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { orderCalls, callLabel, callStatusLabel, plainLimitations, replayErrorMessage } from './replayLabels';
import {
  listDecisionCalls,
  listPolicyVersions,
  replayPolicy,
  type PolicyVersionInfo,
  type ReplayResult,
} from '@/services/decision/decisionApi';

/** Re-run a stored decision against another version of the same policy. */
export default function ReplayPage() {
  const { name = '' } = useParams<{ name: string }>();
  const navigate = useNavigate();
  const [versions, setVersions] = useState<PolicyVersionInfo[]>([]);
  const [calls, setCalls] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  const [callName, setCallName] = useState('');
  const [target, setTarget] = useState('');
  const [running, setRunning] = useState(false);
  const [outcome, setOutcome] = useState<ReplayResult | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    Promise.all([listPolicyVersions(name), listDecisionCalls({ filters: { policy: name }, limit_page_length: 25, order_by: 'creation desc' })])
      .then(([v, c]) => {
        setVersions(v.versions);
        setTarget(v.versions[0]?.name ?? '');
        setCalls(orderCalls(c.rows));
      })
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, [name]);

  const run = async () => {
    setRunning(true);
    setError('');
    try {
      setOutcome(await replayPolicy({ decision_call: callName, target_policy_version: target }));
    } catch (e) {
      setOutcome(null);
      setError(replayErrorMessage(getFrappeErrorMessage(e)));
    } finally {
      setRunning(false);
    }
  };

  const answers = outcome?.result.response?.answers ?? {};

  return (
    <PageFrame
      title="Replay"
      meta={<span className="font-mono">{name}</span>}
      actions={
        <Button variant="outline" size="sm" onClick={() => navigate(`/decision-policies/${encodeURIComponent(name)}/versions`)}>
          Versions
        </Button>
      }
    >
      <RuntimeDisabledBanner />
      {loading ? (
        <div className="flex justify-center py-12"><Loader2 className="h-6 w-6 animate-spin text-steel-soft" /></div>
      ) : calls.length === 0 || versions.length === 0 ? (
        <DecisionEmptyState
          icon={RotateCcw}
          title="Nothing to replay yet"
          description="Replay needs a published version and at least one recorded call for this policy."
        />
      ) : (
        <div className="max-w-2xl space-y-4">
          <div className="space-y-1.5">
            <p className="text-sm text-ink">Recorded call</p>
            <PickSelect
              label="Recorded call"
              value={callName}
              onChange={setCallName}
              placeholder="Choose a call"
              options={calls.map((c, i) => ({ value: String(c.name), label: callLabel(c, i) }))}
            />
          </div>
          <div className="space-y-1.5">
            <p className="text-sm text-ink">Run against</p>
            <PickSelect
              label="Run against"
              value={target}
              onChange={setTarget}
              options={versions.map((v) => ({ value: v.name, label: `Version ${v.version} (${v.status})` }))}
            />
          </div>
          <Button onClick={run} disabled={running || !callName || !target}>
            {running && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
            Replay
          </Button>

          {error && (
            <p role="alert" className="rounded border border-line bg-panel p-3 text-sm text-signal-ink">
              {error}
            </p>
          )}

          {outcome && (
            <section className="space-y-2 rounded border border-line p-4" aria-label="Replay result">
              <p className="text-sm text-steel">
                Replay finished: <span className="text-ink">{callStatusLabel(outcome.result.status)}</span>.{' '}
                <button
                  type="button"
                  className="text-signal-ink underline"
                  onClick={() => navigate(`/executions/decisions/${encodeURIComponent(outcome.replay_decision_call)}`)}
                >
                  Open the replayed call
                </button>
              </p>
              {Object.entries(answers).map(([id, ans]) => {
                const shown = formatAnswerValue({ kind: ans.kind, value: ans.value });
                return (
                  <p key={id} className="text-sm">
                    <span className="text-steel">{id.replace(/_/g, ' ')}</span>: <span className="text-ink">{shown.text}</span>
                    <span className="text-steel"> ({Math.round(Number(ans.confidence) * 100)}% confident)</span>
                  </p>
                );
              })}
              {plainLimitations(outcome.limitations).map((l) => (
                <p key={l} className="text-xs text-steel">{l}</p>
              ))}
            </section>
          )}
        </div>
      )}
    </PageFrame>
  );
}
