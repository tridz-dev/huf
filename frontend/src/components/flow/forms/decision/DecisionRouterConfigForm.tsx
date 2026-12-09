import { useRef, useState } from 'react';
import { Button } from '../../../ui/button';
import { Label } from '../../../ui/label';
import { Textarea } from '../../../ui/textarea';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../../ui/select';
import { FieldHint } from '../../FieldHint';
import { Input } from '../../../ui/input';
import { type ActionFormProps, Section } from '../formKit';
import { PolicyPicker } from './PolicyPicker';
import { useFlowContext } from '../../../../contexts/FlowContext';
import { useFlowPermissions } from '@/hooks/flow/useFlowPermissions';
import { edgeRoute, makeFlowEdge } from '../../../../services/flowSerializer';
import type { PolicyDefinition } from '@/components/decision/policyDefinition';
import { runDecision } from '@/services/decision/decisionApi';
import { type BranchEdge, assignBranch, policyChoices, validateDecisionRouter } from '../../decision/decisionRouterModel';

/** `path` is where the run holds the value; `target` is where the policy reads it (its own binding path). */
type Binding = { name: string; path: string; target?: string };

const stripRoot = (path: string) => path.replace(/^\$\.?/, '');

/** Nested sample state in the shape the policy reads (`ticket.subject` -> `{"ticket":{"subject":...}}`). */
export function sampleFromBindings(paths: string[]): string {
  const root: Record<string, unknown> = {};
  for (const raw of paths) {
    const keys = stripRoot(raw).split('.').filter(Boolean);
    if (keys.length === 0) continue;
    let node = root;
    keys.forEach((k, i) => {
      if (i === keys.length - 1) {
        if (typeof node[k] !== 'object') node[k] = 'example text';
      } else {
        if (typeof node[k] !== 'object' || node[k] === null) node[k] = {};
        node = node[k] as Record<string, unknown>;
      }
    });
  }
  return JSON.stringify(root, null, 2);
}

/**
 * Settings of a router step that a published Decision Policy decides: the policy, where each answer goes,
 * where state comes from, and a try-it box. The fallback path is the step's "when unsure" path.
 */
export function DecisionRouterConfigForm({ nodeId, cfg, patch, f, Err }: ActionFormProps) {
  const { activeFlow, updateEdges } = useFlowContext();
  const { canManage } = useFlowPermissions();
  const edges = activeFlow?.edges ?? [];
  const nodes = activeFlow?.nodes ?? [];
  const decision = (cfg.decision && typeof cfg.decision === 'object' ? cfg.decision : {}) as Record<string, unknown>;
  const policy = typeof decision.policy === 'string' ? decision.policy : '';
  const bindings = (Array.isArray(decision.state_bindings) ? decision.state_bindings : []) as Binding[];
  const [def, setDef] = useState<PolicyDefinition | null>(null);
  const [known, setKnown] = useState(true);
  const [sample, setSample] = useState('{}');
  const sampleEdited = useRef(false);
  const picked = useRef(false);
  const [tryOut, setTryOut] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const choices = policyChoices(def);
  const setDecision = (change: Record<string, unknown>) => patch({ decision: { ...decision, ...change } });
  const out = edges.filter((e) => e.source === nodeId && edgeRoute(e) === 'option');
  const branches: BranchEdge[] = out.map((e) => ({ id: e.id, target: e.target, label: typeof e.label === 'string' ? e.label : '' }));
  const hasFallback = edges.some((e) => e.source === nodeId && edgeRoute(e) === 'default');
  const targets = nodes.filter((n) => n.id !== nodeId);
  const nameOf = (id: string) => nodes.find((n) => n.id === id)?.data.label || id;
  const problems = policy ? validateDecisionRouter({ policy, choices, policyKnown: known, branches, hasFallback }) : [];

  const onPolicy = (name: string) => {
    picked.current = true;
    const pinned = def && name === policy ? bindings : [];
    setDecision({ policy: name, state_bindings: pinned, instructions: undefined });
  };
  const policyPaths = new Map((def?.state_bindings ?? []).map((b) => [b.name, b.path]));
  // What the policy reads for each binding. Shown without touching the saved flow, so opening the panel never marks it Unsaved.
  const shown: Binding[] = bindings.length > 0 ? bindings : (def?.state_bindings ?? []).map((b) => ({ name: b.name, path: b.path, target: b.path }));
  const onDefinition = (d: PolicyDefinition | null, isKnown: boolean) => {
    setDef(d);
    setKnown(isKnown || !policy);
    if (d?.state_bindings?.length && !sampleEdited.current) setSample(sampleFromBindings(d.state_bindings.map((b) => b.path)));
    if (!d?.state_bindings?.length || !picked.current) return;
    picked.current = false;
    // Only right after the user chose a policy: start from its own paths, the run holds the data there unless told otherwise.
    if (bindings.length === 0) setDecision({ state_bindings: d.state_bindings.map((b) => ({ name: b.name, path: b.path, target: b.path })) });
  };
  const setPath = (name: string, path: string) =>
    setDecision({
      state_bindings: shown.map((b) => {
        const target = b.target || policyPaths.get(b.name);
        return b.name === name ? { ...b, path, ...(target ? { target } : {}) } : b;
      }),
    });

  const route = (choice: string, target: string) =>
    updateEdges(
      assignBranch(edges, nodeId, choice, target, (e) => edgeRoute(e) === 'option', (t, label) => ({
        ...makeFlowEdge(nodeId, t, 'option', { label, index: 0, expression: '' }),
      })),
    );
  const targetOf = (choice: string) => branches.find((b) => b.label.trim().toLowerCase() === choice.toLowerCase())?.target ?? '';

  const tryIt = async () => {
    setBusy(true);
    try {
      const state = JSON.parse(sample || '{}');
      const res = await runDecision({ policy, state, surface: 'flow_router' });
      const answer = Object.values(res.response?.answers ?? {})[0] as { value?: unknown; confidence?: number } | undefined;
      const value = answer?.value != null ? String(answer.value) : '';
      const target = value ? targetOf(value) : '';
      setTryOut(value ? `Answer: ${value}. ${target ? `Goes to ${nameOf(target)}.` : 'No path for this answer: the unsure path is taken.'}` : 'No answer: the unsure path is taken.');
    } catch {
      setTryOut('The sample could not be run. Check that it is valid JSON and the decision runtime is on.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title="Decision policy" hint="A published policy answers a question about the data, and each answer follows its own path.">
      <PolicyPicker value={policy} onChange={onPolicy} onDefinition={onDefinition} disabled={!canManage} />
      <Err field="decision" />
      {choices.length > 0 ? (
        <div className="space-y-2" data-testid={f('decision-branches')}>
          <Label size="sm">Where each answer goes</Label>
          {choices.map((c) => (
            <div key={c.value} className="space-y-1" data-testid={`decision-branch-${c.value}`}>
              <span className="text-xs font-medium">{c.value}</span>
              {c.description ? <FieldHint>{c.description}</FieldHint> : null}
              <Select value={targetOf(c.value) || undefined} onValueChange={(v) => route(c.value, v)} disabled={!canManage}>
                <SelectTrigger aria-label={`Path for ${c.value}`} data-testid={`decision-branch-target-${c.value}`}>
                  <SelectValue placeholder="Choose the next step" />
                </SelectTrigger>
                <SelectContent>
                  {targets.map((n) => (
                    <SelectItem key={n.id} value={n.id}>{nameOf(n.id)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          ))}
        </div>
      ) : null}
      {shown.length > 0 ? (
        <div className="space-y-2" data-testid="decision-bindings">
          <Label size="sm">Data the policy reads</Label>
          {shown.map((b) => (
            <div key={b.name} className="space-y-1">
              <span className="text-xs font-medium">{b.name}</span>
              {b.target || policyPaths.get(b.name) ? <FieldHint>{`The policy reads ${stripRoot(b.target || policyPaths.get(b.name) || '')}`}</FieldHint> : null}
              <Input aria-label={`Source of ${b.name}`} value={b.path} disabled={!canManage} onChange={(e) => setPath(b.name, e.target.value)} />
            </div>
          ))}
        </div>
      ) : null}
      {policy ? (
        <div className="space-y-1" data-testid="decision-try">
          <Label htmlFor="decision-sample" size="sm">Try it with sample data</Label>
          <Textarea id="decision-sample" rows={3} value={sample} onChange={(e) => { sampleEdited.current = true; setSample(e.target.value); }} />
          <Button type="button" variant="outline" size="sm" onClick={tryIt} disabled={busy} data-testid="decision-try-run">Run the policy</Button>
          {tryOut ? <p className="text-xs" data-testid="decision-try-result">{tryOut}</p> : null}
        </div>
      ) : null}
      {problems.length > 0 ? (
        <ul className="space-y-1 text-xs text-destructive" data-testid="decision-problems">
          {problems.map((p) => <li key={p}>{p}</li>)}
        </ul>
      ) : null}
    </Section>
  );
}
