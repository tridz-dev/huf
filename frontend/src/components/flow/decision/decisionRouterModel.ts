import type { PolicyDefinition } from '@/components/decision/policyDefinition';

/** One answer a policy can give, which becomes one branch of the router step. */
export interface PolicyChoice {
  question: string;
  value: string;
  description: string;
}

export interface BranchEdge {
  id: string;
  target: string;
  label: string;
}

/** The choices of the question the router follows: the first "pick one" question of the policy. */
export function policyChoices(def: Pick<PolicyDefinition, 'questions'> | null | undefined): PolicyChoice[] {
  const q = def?.questions?.find((x) => x.kind === 'select');
  if (!q) return [];
  return q.options.map((o) => ({ question: q.id, value: o.id, description: o.description }));
}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** Branch (option edge) that carries this choice, matched by its label. */
export function branchFor(choice: string, branches: BranchEdge[]): BranchEdge | undefined {
  return branches.find((b) => same(b.label, choice));
}

export interface RouterCheck {
  policy: string;
  choices: PolicyChoice[];
  policyKnown: boolean;
  branches: BranchEdge[];
  hasFallback: boolean;
}

/** Plain-language problems with a policy-driven router step; empty when it is ready to run. */
export function validateDecisionRouter(c: RouterCheck): string[] {
  const out: string[] = [];
  if (!c.policy) return ['Choose the policy that decides this step.'];
  if (!c.policyKnown) out.push('This policy is not published or no longer exists. Choose another one.');
  if (c.policyKnown && c.choices.length === 0) out.push('This policy has no pick-one question, so it cannot choose a path.');
  const missing = c.choices.filter((ch) => !branchFor(ch.value, c.branches)).map((ch) => ch.value);
  if (missing.length > 0) out.push(`No path yet for: ${missing.join(', ')}.`);
  const stray = c.branches.filter((b) => b.label.trim() !== '' && c.choices.length > 0 && !c.choices.some((ch) => same(ch.value, b.label)));
  if (stray.length > 0) out.push(`These paths match no answer of the policy: ${stray.map((b) => b.label).join(', ')}.`);
  if (!c.hasFallback) out.push('Choose where to go when the policy is unsure or fails.');
  return out;
}

/** Edges after pointing the branch of `choice` at `target`; a missing branch is created, an empty target removes it. */
export function assignBranch<E extends { id: string; source: string; target: string; label?: unknown }>(
  edges: E[],
  nodeId: string,
  choice: string,
  target: string,
  isOption: (e: E) => boolean,
  make: (target: string, label: string) => E,
): E[] {
  const mine = (e: E) => e.source === nodeId && isOption(e) && typeof e.label === 'string' && same(e.label, choice);
  const rest = edges.filter((e) => !mine(e));
  return target ? [...rest, make(target, choice)] : rest;
}
