import { useState, useEffect, useRef } from 'react';
import { Loader2, AlertCircle, ChevronDown, Plus, X } from 'lucide-react';
import { deploymentLabels, firstUsableModel, splitDeployments } from '@/components/decision/policy/deploymentPickers';
import { toast } from 'sonner';
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import {
  listDecisionModels,
  runDecision,
  type DecisionModel,
  type RunDecisionResult,
} from '@/services/decision/decisionApi';
import {
  QuestionBuilder,
  newPolicyDefinition,
  type PolicyDefinition,
} from '@/components/decision/QuestionBuilder';
import { DecisionCompareView } from '@/components/playground/compare/DecisionCompareView';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { usePermissions } from '@/contexts/PermissionsContext';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { cn } from '@/lib/utils';
import { ConfigStripCell, flushTriggerClass } from './ConfigStrip';
import { ModelSelect } from '@/components/decision/policy/ModelSelect';
import { DecisionResultPanel, EMPTY_STATE_MESSAGE, isEmptyState, Panel } from '@/components/decision/DecisionResultPanel';

const AUTO_DEPLOYMENT = 'auto';

interface DecisionPlaygroundPanelProps {
  /** Incremented by the Playground header's Run button; each change triggers one run. */
  runRequest: number;
  onRunningChange?: (running: boolean) => void;
  /** Policy name preselected from the Run in Playground link. */
  initialPolicy?: string;
}

type PolicyMode = 'published' | 'adhoc';
type PanelMode = 'decision' | 'compare';

interface DecisionCandidate {
  id: string;
  description: string;
}

const chevron = <ChevronDown className="h-3.5 w-3.5 text-steel" strokeWidth={1.8} />;

export function DecisionPlaygroundPanel({ runRequest, onRunningChange, initialPolicy }: DecisionPlaygroundPanelProps) {
  const { hasCapability } = usePermissions();
  const isAdmin = hasCapability('decision.admin');
  const canAuthor = hasCapability('decision.author');

  // Panel mode (decision vs compare)
  const [panelMode, setPanelMode] = useState<PanelMode>('decision');

  // Models and deployments
  const [models, setModels] = useState<DecisionModel[]>([]);
  const [modelsLoading, setModelsLoading] = useState(true);
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [selectedDeployment, setSelectedDeployment] = useState<string>(AUTO_DEPLOYMENT);

  // Policy vs ad-hoc mode
  const [policyMode, setPolicyMode] = useState<PolicyMode>('published');
  const [selectedPolicy, setSelectedPolicy] = useState<string>(initialPolicy ?? '');
  const [adHocDefinition, setAdHocDefinition] = useState<PolicyDefinition | null>(() =>
    newPolicyDefinition('playground_ad_hoc')
  );
  const [policies, setPolicies] = useState<{ name: string; policy_name?: string }[]>([]);
  const [policiesLoading, setPoliciesLoading] = useState(true);

  // State and candidates
  const [state, setState] = useState<string>('');
  const [stateError, setStateError] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<DecisionCandidate[]>([]);
  const [candidateInput, setCandidateInput] = useState<string>('');

  // Result
  const [result, setResult] = useState<RunDecisionResult | null>(null);
  const [resultLoading, setResultLoading] = useState(false);

  const currentModel = models.find((m) => m.name === selectedModel);
  const deployments = currentModel?.deployments ?? [];
  const stateBytes = new TextEncoder().encode(state).length;
  // 0/undefined means the model has no declared limit -- treat it as "not enforced
  // client-side" rather than silently turning it into a false "0 bytes allowed" ceiling
  // that flags every non-empty state as too large.
  const stateLimit = currentModel?.state_limit && currentModel.state_limit > 0
    ? currentModel.state_limit
    : null;
  const stateTooLarge = stateLimit !== null && stateBytes > stateLimit;

  useEffect(() => {
    onRunningChange?.(resultLoading);
  }, [resultLoading, onRunningChange]);

  // Load models on mount
  useEffect(() => {
    (async () => {
      setModelsLoading(true);
      try {
        const loadedModels = await listDecisionModels();
        setModels(loadedModels);
        if (loadedModels.length > 0) {
          setSelectedModel(firstUsableModel(loadedModels)?.name ?? '');
        }
      } catch (error) {
        toast.error(`Failed to load decision models: ${getFrappeErrorMessage(error)}`);
      } finally {
        setModelsLoading(false);
      }
    })();
  }, []);

  // Load published, enabled Decision Policies for the "Policy" mode picker
  useEffect(() => {
    (async () => {
      setPoliciesLoading(true);
      try {
        const rows = await db.getDocList(doctype['Decision Policy'], {
          fields: ['name', 'policy_name'],
          filters: [
            ['enabled', '=', 1],
            ['current_version', '!=', ''],
          ],
          limit: 200,
        });
        setPolicies((rows as { name: string; policy_name?: string }[]) || []);
      } catch (error) {
        toast.error(`Failed to load decision policies: ${getFrappeErrorMessage(error)}`);
      } finally {
        setPoliciesLoading(false);
      }
    })();
  }, []);

  const handleRun = async () => {
    if (resultLoading) return;
    if (!selectedModel) {
      toast.error('Select a model');
      return;
    }

    if (policyMode === 'published' && !selectedPolicy) {
      toast.error('Select a policy');
      return;
    }

    if (policyMode === 'adhoc' && !adHocDefinition) {
      toast.error('Define ad-hoc questions');
      return;
    }

    if (isEmptyState(state)) {
      setStateError(EMPTY_STATE_MESSAGE);
      return;
    }
    setStateError(null);

    setResultLoading(true);
    try {
      const runParams: Parameters<typeof runDecision>[0] = {
        decision_model: selectedModel,
        state: state || '{}',
        origin_type: 'Playground',
      };

      if (selectedDeployment !== AUTO_DEPLOYMENT) {
        runParams.pinned_deployment = selectedDeployment;
      }

      if (candidates.length > 0) {
        runParams.candidates = candidates;
      }

      if (policyMode === 'published') {
        runParams.policy = selectedPolicy;
      } else if (policyMode === 'adhoc' && adHocDefinition) {
        runParams.definition = adHocDefinition as unknown as Record<string, unknown>;
      }

      setResult(await runDecision(runParams));
    } catch (error) {
      toast.error(`Failed to run decision: ${getFrappeErrorMessage(error)}`);
    } finally {
      setResultLoading(false);
    }
  };

  // The header Run button lives in PlaygroundShell; it signals here via runRequest.
  // Only a change after mount is a click: the counter outlives this panel (it lives on
  // PlaygroundPage), so switching tabs back to Decision must not replay the last run.
  const handleRunRef = useRef(handleRun);
  handleRunRef.current = handleRun;
  const handledRunRequest = useRef(runRequest);
  useEffect(() => {
    if (runRequest === handledRunRequest.current) return;
    handledRunRequest.current = runRequest;
    void handleRunRef.current();
  }, [runRequest]);

  const handleAddCandidate = () => {
    if (!candidateInput.trim()) {
      toast.error('Enter a candidate ID');
      return;
    }
    setCandidates([...candidates, { id: candidateInput.trim(), description: '' }]);
    setCandidateInput('');
  };

  const handleRemoveCandidate = (index: number) => {
    setCandidates(candidates.filter((_, i) => i !== index));
  };

  if (modelsLoading) {
    return (
      <div className="flex h-full items-center justify-center bg-paper">
        <Loader2 className="h-6 w-6 animate-spin text-steel-soft" />
      </div>
    );
  }

  if (models.length === 0) {
    return (
      <div className="flex h-full flex-col items-center justify-center bg-paper p-6 text-center">
        <AlertCircle className="mb-4 h-8 w-8 text-steel-soft" />
        <p className="mb-2 font-medium text-ink">No decision models available</p>
        <p className="text-sm text-steel-soft">Set up a Decision model in AI providers & models first.</p>
      </div>
    );
  }

  const { usable: usableDeps, unusable: unusableDeps } = splitDeployments(deployments);
  const depLabels = deploymentLabels(deployments);

  const isAdHoc = policyMode === 'adhoc';

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto">
      <div className="px-5 pt-[18px] empty:hidden">
        <RuntimeDisabledBanner />
      </div>
      {/* Mode Tabs */}
      <div className="border-b border-line px-5 pt-4">
        <Tabs value={panelMode} onValueChange={(value) => setPanelMode(value as PanelMode)}>
          <TabsList className="grid w-full grid-cols-2 max-w-xs">
            <TabsTrigger value="decision" aria-controls={undefined}>Decision</TabsTrigger>
            <TabsTrigger value="compare" aria-controls={undefined}>Compare</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      {/* Decision Mode */}
      {panelMode === 'decision' && (
        <>
      {/* Config strip -- same cell pattern as the Playground tab's ConfigStrip */}
      <div className="px-5 pt-[18px]">
        <div
          className={cn(
            'grid rounded border border-line bg-panel max-lg:grid-cols-2',
            isAdHoc ? 'grid-cols-3' : 'grid-cols-4',
            '[&>div:not(:last-child)]:border-r [&>div]:border-line'
          )}
        >
          <ConfigStripCell label="Model" hint="Canonical decision model for this run">
            <ModelSelect
              value={selectedModel}
              onChange={(v) => {
                setSelectedModel(v);
                setSelectedDeployment(AUTO_DEPLOYMENT);
              }}
              models={models}
              ariaLabel="Model"
              className={flushTriggerClass}
              icon={chevron}
            />
          </ConfigStripCell>

          <ConfigStripCell
            label="Provider"
            hint="Which provider serves the model. Auto follows the deployment priority and fails over down the chain; picking one pins the run to it, with no failover."
          >
            <Select
              value={selectedDeployment}
              onValueChange={setSelectedDeployment}
              disabled={deployments.length === 0}
            >
              <SelectTrigger aria-label="Provider" className={flushTriggerClass} icon={chevron}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={AUTO_DEPLOYMENT}>Auto (failover)</SelectItem>
                {usableDeps.map((dep) => (
                  <SelectItem key={dep.name} value={dep.name}>
                    {depLabels[dep.name]}
                  </SelectItem>
                ))}
                {unusableDeps.length > 0 && (
                  <SelectGroup>
                    <SelectLabel className="text-steel-soft">Not available</SelectLabel>
                    {unusableDeps.map((dep) => (
                      <SelectItem key={dep.name} value={dep.name} disabled className="text-steel-soft">
                        {depLabels[dep.name]} ({dep.reason})
                      </SelectItem>
                    ))}
                  </SelectGroup>
                )}
              </SelectContent>
            </Select>
          </ConfigStripCell>

          <ConfigStripCell
            label="Mode"
            hint={canAuthor ? 'Run a published policy, or define questions ad hoc' : 'Ad hoc needs decision.author'}
          >
            <Select value={policyMode} onValueChange={(v) => setPolicyMode(v as PolicyMode)}>
              <SelectTrigger aria-label="Mode" className={flushTriggerClass} icon={chevron}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="published">Published policy</SelectItem>
                <SelectItem value="adhoc" disabled={!canAuthor}>
                  Ad hoc
                </SelectItem>
              </SelectContent>
            </Select>
          </ConfigStripCell>

          {!isAdHoc && (
            <ConfigStripCell label="Policy">
              <Select value={selectedPolicy} onValueChange={setSelectedPolicy}>
                <SelectTrigger aria-label="Policy" className={flushTriggerClass} icon={chevron}>
                  <SelectValue placeholder={policiesLoading ? 'Loading…' : 'Select a policy'} />
                </SelectTrigger>
                <SelectContent>
                  {!policiesLoading && policies.length === 0 && (
                    <div className="px-2 py-1.5 text-sm text-muted-foreground">
                      No published policies yet.
                    </div>
                  )}
                  {policies.map((p) => (
                    <SelectItem key={p.name} value={p.name}>
                      {p.policy_name || p.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </ConfigStripCell>
          )}
        </div>
      </div>

      <div
        className={cn(
          'grid min-h-[340px] flex-1 grid-cols-1 gap-4 p-5',
          isAdHoc ? 'lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)_minmax(0,1fr)]' : 'lg:grid-cols-2'
        )}
      >
        {isAdHoc && adHocDefinition && (
          <Panel title="Definition" className="h-full">
            <div className="min-h-0 flex-1 overflow-y-auto px-3.5 py-3">
              <QuestionBuilder value={adHocDefinition} onChange={setAdHocDefinition} />
            </div>
          </Panel>
        )}

        {/* Input: state + candidates */}
        <Panel
          title="State"
          className="h-full"
          aside={
            <span
              className={cn('font-mono text-meta', stateTooLarge ? 'text-status-critical' : 'text-steel-soft')}
              title={stateTooLarge ? `Exceeds the model limit by ${stateBytes - (stateLimit ?? 0)} bytes` : undefined}
            >
              {stateLimit !== null ? `${stateBytes} / ${stateLimit} B` : `${stateBytes} B`}
            </span>
          }
        >
          <Textarea
            value={state}
            onChange={(e) => {
              setState(e.target.value);
              setStateError(null);
            }}
            placeholder={'{"request": "..."}\n\nJSON the state bindings read from.'}
            aria-label="State JSON"
            aria-invalid={stateError ? true : undefined}
            aria-describedby={stateError ? 'decision-state-error' : undefined}
            className="min-h-[180px] flex-1 resize-none rounded-none border-0 px-3.5 py-3 font-mono text-xs leading-relaxed shadow-none placeholder:text-steel focus-visible:ring-0"
          />

          {stateError && (
            <p id="decision-state-error" role="alert" className="border-t border-line px-3.5 py-2 text-ui-text text-destructive">
              {stateError}
            </p>
          )}

          <div className="space-y-2 border-t border-line px-3.5 py-2.5">
            <div
              className="cursor-help font-mono text-meta uppercase text-steel-soft underline decoration-dotted decoration-line underline-offset-2"
              title="Runtime options for select questions, sent alongside the state"
            >
              Candidates · {candidates.length}
            </div>
            <div className="flex gap-2">
              <Input
                size="sm"
                value={candidateInput}
                onChange={(e) => setCandidateInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleAddCandidate();
                  }
                }}
                placeholder="Candidate ID"
                className="font-mono"
              />
              <Button onClick={handleAddCandidate} variant="outline" size="sm" className="gap-1">
                <Plus className="h-3.5 w-3.5" />
                Add
              </Button>
            </div>
            {candidates.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {candidates.map((candidate, index) => (
                  <span
                    key={index}
                    className="inline-flex items-center gap-1 rounded border border-line bg-canvas py-0.5 pl-2 pr-1 font-mono text-xs text-ink"
                  >
                    {candidate.id}
                    <button
                      type="button"
                      onClick={() => handleRemoveCandidate(index)}
                      aria-label={`Remove ${candidate.id}`}
                      className="rounded p-0.5 text-steel hover:text-ink"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>
        </Panel>

        <DecisionResultPanel running={resultLoading} result={result} isAdmin={isAdmin} />
      </div>
        </>
      )}

      {/* Compare Mode */}
      {panelMode === 'compare' && <DecisionCompareView running={resultLoading} />}
    </div>
  );
}
