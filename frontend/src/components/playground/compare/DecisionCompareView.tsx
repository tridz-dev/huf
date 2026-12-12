import { EMPTY_STATE_MESSAGE, effectiveStateLimit, isEmptyState } from '@/components/decision/DecisionResultPanel';
import { useState, useEffect, type ReactNode } from 'react';
import { Loader2, AlertCircle } from 'lucide-react';
import { toast } from 'sonner';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Alert, AlertDescription } from '@/components/ui/alert';
import {
  listDecisionModels,
  runDecision,
  type DecisionModel,
  type RunDecisionResult,
} from '@/services/decision/decisionApi';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { Label } from '@/components/ui/label';
import { ModelSelect } from '@/components/decision/policy/ModelSelect';
import { DeploymentSelect } from '@/components/decision/policy/DeploymentSelect';
import { deploymentLabels, splitDeployments, splitModels } from '@/components/decision/policy/deploymentPickers';

import { ResultColumn, MetricsComparison } from '@/components/playground/compare/CompareResults';

const FormDescription = ({ children }: { children: ReactNode }) => (
  <p className="mt-1 text-xs text-ink-muted">{children}</p>
);

interface DecisionCompareViewProps {
  running: boolean;
}

type CompareMode = 'deployments' | 'models';

interface DecisionCandidate {
  id: string;
  description: string;
}

const INVALID_STATE_MESSAGE = 'State must be valid JSON. Fix it and try again.';

export function DecisionCompareView({ running }: DecisionCompareViewProps) {
  // Compare mode selection
  const [compareMode, setCompareMode] = useState<CompareMode>('deployments');

  // Models
  const [models, setModels] = useState<DecisionModel[]>([]);
  const [modelsLoading, setModelsLoading] = useState(true);

  // Deployments mode state
  const [selectedModelForDeploy, setSelectedModelForDeploy] = useState<string>('');
  const [selectedDeployment1, setSelectedDeployment1] = useState<string>('');
  const [selectedDeployment2, setSelectedDeployment2] = useState<string>('');

  // Models mode state
  const [selectedModel1, setSelectedModel1] = useState<string>('');
  const [selectedModel2, setSelectedModel2] = useState<string>('');

  // Published policy both columns run (required by the server)
  const [policies, setPolicies] = useState<{ name: string; policy_name?: string }[]>([]);
  const [selectedPolicy, setSelectedPolicy] = useState<string>('');

  // Common state
  const [state, setState] = useState<string>('');
  const [stateError, setStateError] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<DecisionCandidate[]>([]);
  const [candidateInput, setCandidateInput] = useState<string>('');

  // Results
  const [result1, setResult1] = useState<RunDecisionResult | null>(null);
  const [result2, setResult2] = useState<RunDecisionResult | null>(null);
  const [error1, setError1] = useState<string | null>(null);
  const [error2, setError2] = useState<string | null>(null);
  const [comparing, setComparing] = useState(false);

  const currentModel = models.find((m) => m.name === selectedModelForDeploy);
  const { usable: usableDeployments, unusable: unusableDeps } = splitDeployments(currentModel?.deployments ?? []);
  const depLabels = deploymentLabels(currentModel?.deployments ?? []);
  const stateBytes = new TextEncoder().encode(state).length;
  const stateLimit = effectiveStateLimit(currentModel?.state_limit);
  const stateTooLarge = stateLimit !== null && stateBytes > stateLimit;

  // Load models on mount
  useEffect(() => {
    (async () => {
      setModelsLoading(true);
      try {
        const loadedModels = await listDecisionModels();
        setModels(loadedModels);
        if (loadedModels.length > 0) {
          // Usable-first: a disabled model is never a default, so the first run cannot fail on it.
          const usable = splitModels(loadedModels).usable;
          setSelectedModelForDeploy(usable[0]?.name ?? '');
          setSelectedModel1(usable[0]?.name ?? '');
          setSelectedModel2((usable[1] ?? usable[0])?.name ?? '');
        }
      } catch (error) {
        toast.error(`Failed to load decision models: ${getFrappeErrorMessage(error)}`);
      } finally {
        setModelsLoading(false);
      }
    })();
  }, []);

  // Published, enabled policies for the picker
  useEffect(() => {
    (async () => {
      try {
        const rows = await db.getDocList(doctype['Decision Policy'], {
          fields: ['name', 'policy_name'],
          filters: [
            ['enabled', '=', 1],
            ['current_version', '!=', ''],
          ],
          limit: 200,
        });
        const list = (rows as { name: string; policy_name?: string }[]) || [];
        setPolicies(list);
        if (list.length > 0) setSelectedPolicy((cur) => cur || list[0].name);
      } catch (error) {
        toast.error(`Failed to load decision policies: ${getFrappeErrorMessage(error)}`);
      }
    })();
  }, []);

  const handleCompare = async () => {
    if (!selectedPolicy) {
      toast.error('Select a policy to run');
      return;
    }
    if (compareMode === 'deployments') {
      if (!selectedModelForDeploy || !selectedDeployment1 || !selectedDeployment2) {
        toast.error('Select a model and two deployments');
        return;
      }
    } else {
      if (!selectedModel1 || !selectedModel2) {
        toast.error('Select two models');
        return;
      }
    }

    if (isEmptyState(state)) {
      setStateError(EMPTY_STATE_MESSAGE);
      return void toast.error(EMPTY_STATE_MESSAGE);
    }
    try {
      JSON.parse(state);
    } catch {
      setStateError(INVALID_STATE_MESSAGE);
      return void toast.error(INVALID_STATE_MESSAGE);
    }
    setStateError(null);

    setComparing(true);
    try {
      const baseParams = {
        policy: selectedPolicy,
        state: state || '{}',
        origin_type: 'Playground' as const,
        candidates: candidates.length > 0 ? candidates : undefined,
      };

      let params1: Parameters<typeof runDecision>[0];
      let params2: Parameters<typeof runDecision>[0];

      if (compareMode === 'deployments') {
        params1 = {
          ...baseParams,
          decision_model: selectedModelForDeploy,
          pinned_deployment: selectedDeployment1,
        };
        params2 = {
          ...baseParams,
          decision_model: selectedModelForDeploy,
          pinned_deployment: selectedDeployment2,
        };
      } else {
        params1 = {
          ...baseParams,
          decision_model: selectedModel1,
        };
        params2 = {
          ...baseParams,
          decision_model: selectedModel2,
        };
      }

      setResult1(null);
      setResult2(null);
      setError1(null);
      setError2(null);
      const [res1, res2] = await Promise.allSettled([
        runDecision(params1),
        runDecision(params2),
      ]);

      if (res1.status === 'fulfilled') setResult1(res1.value);
      else setError1(getFrappeErrorMessage(res1.reason));
      if (res2.status === 'fulfilled') setResult2(res2.value);
      else setError2(getFrappeErrorMessage(res2.reason));
    } catch (error) {
      toast.error(`Failed to compare decisions: ${getFrappeErrorMessage(error)}`);
    } finally {
      setComparing(false);
    }
  };

  const handleAddCandidate = () => {
    if (!candidateInput.trim()) {
      toast.error('Enter a candidate ID');
      return;
    }
    setCandidates([...candidates, { id: candidateInput, description: '' }]);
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

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto bg-paper">
      <div className="flex flex-1 flex-col gap-4 p-5">
        {/* Configuration Panel */}
        <div className="rounded border border-line bg-panel p-4">
          <h3 className="mb-4 font-medium text-ink">Comparison</h3>

          {/* Policy both columns run */}
          <div className="mb-4">
            <Label className="mb-2 block text-sm font-medium text-ink">Policy</Label>
            <Select value={selectedPolicy} onValueChange={setSelectedPolicy}>
              <SelectTrigger aria-label="Policy">
                <SelectValue placeholder="Select a published policy…" />
              </SelectTrigger>
              <SelectContent>
                {policies.map((p) => (
                  <SelectItem key={p.name} value={p.name}>
                    {p.policy_name || p.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FormDescription>
              {policies.length === 0 ? 'No published policies yet. Publish one first.' : 'Published policy run on both sides'}
            </FormDescription>
          </div>

          {/* Compare mode */}
          <div className="mb-4">
            <Label className="mb-2 block text-sm font-medium text-ink">Compare</Label>
            <Tabs value={compareMode} onValueChange={(value) => setCompareMode(value as CompareMode)}>
              <TabsList className="grid w-full grid-cols-2">
                <TabsTrigger value="deployments" aria-controls={undefined}>Deployments</TabsTrigger>
                <TabsTrigger value="models" aria-controls={undefined}>Models</TabsTrigger>
              </TabsList>
            </Tabs>
            <FormDescription>
              {compareMode === 'deployments'
                ? 'Run the same model on two different deployments'
                : 'Run two different models on the same state'}
            </FormDescription>
          </div>

          {compareMode === 'deployments' ? (
            <>
              {/* Model picker for deployment mode */}
              <div className="mb-4">
                <Label className="mb-2 block text-sm font-medium text-ink">Model</Label>
                <ModelSelect value={selectedModelForDeploy} onChange={setSelectedModelForDeploy} models={models} ariaLabel="Model" />
                <FormDescription>Decision model to test</FormDescription>
              </div>

              {/* Deployment 1 */}
              <div className="mb-4">
                <Label className="mb-2 block text-sm font-medium text-ink">Deployment 1</Label>
                <DeploymentSelect n={1} value={selectedDeployment1} onChange={setSelectedDeployment1} usable={usableDeployments} unusable={unusableDeps} labels={depLabels} />
                <FormDescription>First deployment for comparison</FormDescription>
              </div>

              {/* Deployment 2 */}
              <div className="mb-4">
                <Label className="mb-2 block text-sm font-medium text-ink">Deployment 2</Label>
                <DeploymentSelect n={2} value={selectedDeployment2} onChange={setSelectedDeployment2} usable={usableDeployments} unusable={unusableDeps} labels={depLabels} />
                <FormDescription>Second deployment for comparison</FormDescription>
              </div>
            </>
          ) : (
            <>
              {/* Model 1 for models mode */}
              <div className="mb-4">
                <Label className="mb-2 block text-sm font-medium text-ink">Model 1</Label>
                <ModelSelect value={selectedModel1} onChange={setSelectedModel1} models={models} ariaLabel="Model 1" />
                <FormDescription>First model for comparison</FormDescription>
              </div>

              {/* Model 2 for models mode */}
              <div className="mb-4">
                <Label className="mb-2 block text-sm font-medium text-ink">Model 2</Label>
                <ModelSelect value={selectedModel2} onChange={setSelectedModel2} models={models} ariaLabel="Model 2" />
                <FormDescription>Second model for comparison</FormDescription>
              </div>
            </>
          )}
        </div>

        {/* State editor */}
        <div className="rounded border border-line bg-panel p-4">
          <div className="mb-2 flex items-center justify-between">
            <Label className="text-sm font-medium text-ink">State</Label>
            <div
              className={`font-mono text-xs ${
                stateTooLarge ? 'text-status-critical' : 'text-steel-soft'
              }`}
            >
              {stateLimit === null ? `${stateBytes} bytes` : `${stateBytes} / ${stateLimit} bytes`}
            </div>
          </div>
          <Textarea
            value={state}
            onChange={(e) => {
              setState(e.target.value);
              setStateError(null);
            }}
            aria-invalid={stateError ? true : undefined}
            aria-describedby={stateError ? 'compare-state-error' : undefined}
            placeholder='{"request": "..."}'
            className="mb-2 font-mono text-xs"
            rows={6}
          />
          <FormDescription>Context as JSON</FormDescription>
          {stateError && (
            <p id="compare-state-error" role="alert" className="mt-2 text-sm text-destructive">{stateError}</p>
          )}
          {stateTooLarge && (
            <Alert variant="destructive" className="mt-2">
              <AlertCircle className="h-4 w-4" />
              <AlertDescription>State exceeds model limit by {stateBytes - (stateLimit ?? 0)} bytes</AlertDescription>
            </Alert>
          )}
        </div>

        {/* Candidates */}
        <div className="rounded border border-line bg-panel p-4">
          <Label className="mb-2 block text-sm font-medium text-ink">Candidates</Label>
          <div className="mb-2 flex gap-2">
            <Input
              value={candidateInput}
              onChange={(e) => setCandidateInput(e.target.value)}
              placeholder="Candidate ID"
            />
            <Button onClick={handleAddCandidate} variant="outline" size="sm">
              Add
            </Button>
          </div>
          {candidates.length > 0 && (
            <div className="space-y-2">
              {candidates.map((candidate, index) => (
                <div key={index} className="flex items-center justify-between rounded bg-canvas p-2">
                  <code className="text-xs text-ink">{candidate.id}</code>
                  <Button
                    onClick={() => handleRemoveCandidate(index)}
                    variant="ghost"
                    size="sm"
                    className="h-auto px-2 py-1"
                  >
                    Remove
                  </Button>
                </div>
              ))}
            </div>
          )}
          <FormDescription>Options for select/score questions</FormDescription>
        </div>

        {/* Compare button */}
        <Button onClick={handleCompare} disabled={running || comparing} className="w-full">
          {running || comparing ? (
            <>
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Comparing
            </>
          ) : (
            'Compare'
          )}
        </Button>

        {/* Results */}
        {(result1 || result2 || error1 || error2) && (
          <div className="rounded border border-line bg-panel p-4">
            <h3 className="mb-4 font-medium text-ink">Results</h3>

            <div className="grid grid-cols-2 gap-4">
              {/* Left side result */}
              <div className="rounded bg-canvas p-3">
                <h4 className="mb-3 text-sm font-medium text-ink">
                  {compareMode === 'deployments' ? 'Deployment 1' : 'Model 1'}
                </h4>
                {result1 ? (
                  <ResultColumn result={result1} />
                ) : error1 ? (
                  <Alert variant="destructive">
                    <AlertDescription>{error1}</AlertDescription>
                  </Alert>
                ) : (
                  <div className="text-xs text-steel-soft">Waiting for comparison</div>
                )}
              </div>

              {/* Right side result */}
              <div className="rounded bg-canvas p-3">
                <h4 className="mb-3 text-sm font-medium text-ink">
                  {compareMode === 'deployments' ? 'Deployment 2' : 'Model 2'}
                </h4>
                {result2 ? (
                  <ResultColumn result={result2} />
                ) : error2 ? (
                  <Alert variant="destructive">
                    <AlertDescription>{error2}</AlertDescription>
                  </Alert>
                ) : (
                  <div className="text-xs text-steel-soft">Waiting for comparison</div>
                )}
              </div>
            </div>

            {/* Comparison metrics */}
            {result1?.response && result2?.response && (
              <div className="mt-4 border-t border-line pt-4">
                <h4 className="mb-3 text-sm font-medium text-ink">Metrics Comparison</h4>
                <MetricsComparison result1={result1} result2={result2} />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
