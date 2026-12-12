import { describe, expect, it } from 'vitest';
import { assignBranch, policyChoices, validateDecisionRouter, type BranchEdge } from './decisionRouterModel';

const def = { questions: [{ id: 'q1', kind: 'select' as const, instructions: '', options: [{ id: 'billing', description: 'Money' }, { id: 'tech', description: '' }] }] };
const br = (label: string, target = 'x'): BranchEdge => ({ id: label, target, label });

describe('decisionRouterModel', () => {
  it('lists the choices of the first pick-one question', () => {
    expect(policyChoices(def).map((c) => c.value)).toEqual(['billing', 'tech']);
    expect(policyChoices(null)).toEqual([]);
  });
  it('asks for a policy first', () => {
    expect(validateDecisionRouter({ policy: '', choices: [], policyKnown: false, branches: [], hasFallback: false })).toHaveLength(1);
  });
  it('reports missing, stray and fallback problems', () => {
    const choices = policyChoices(def);
    const msgs = validateDecisionRouter({ policy: 'p', choices, policyKnown: true, branches: [br('Billing'), br('refund')], hasFallback: false });
    expect(msgs.join(' ')).toMatch(/No path yet for: tech/);
    expect(msgs.join(' ')).toMatch(/match no answer of the policy: refund/);
    expect(msgs.join(' ')).toMatch(/unsure or fails/);
  });
  it('is clean when every choice has a path and a fallback exists', () => {
    expect(validateDecisionRouter({ policy: 'p', choices: policyChoices(def), policyKnown: true, branches: [br('billing'), br('tech')], hasFallback: true })).toEqual([]);
  });
  it('flags an unpublished policy', () => {
    expect(validateDecisionRouter({ policy: 'p', choices: [], policyKnown: false, branches: [], hasFallback: true })[0]).toMatch(/not published/);
  });
  it('creates, retargets and removes a branch per choice', () => {
    type E = { id: string; source: string; target: string; label?: unknown };
    const make = (t: string, l: string): E => ({ id: `s-${l}-${t}`, source: 's', target: t, label: l });
    const opt = () => true;
    const a = assignBranch<E>([], 's', 'billing', 'n1', opt, make);
    expect(a).toHaveLength(1);
    const b = assignBranch<E>(a, 's', 'Billing', 'n2', opt, make);
    expect(b.map((e) => e.target)).toEqual(['n2']);
    expect(assignBranch<E>(b, 's', 'billing', '', opt, make)).toEqual([]);
  });
});
