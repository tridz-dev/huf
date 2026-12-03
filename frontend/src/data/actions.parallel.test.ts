// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { ACTION_CARD_CONTRACT, actionOptions } from './actions';
import { defaultActionConfig } from '@/lib/flow-history/actionDefaults';
import { parallelProblems } from '@/lib/flow-steps/parallelConfig';
import { validateNode } from '@/lib/flow-graph/flowValidation';

describe('Run in parallel palette card', () => {
  it('is a control card that maps to the parallel step', () => {
    const card = actionOptions.find((a) => a.id === 'parallel');
    expect(card?.category).toBe('control');
    expect(card?.name).toBe('Run in parallel');
    expect(ACTION_CARD_CONTRACT.parallel).toEqual({ configType: 'parallel', backendType: 'parallel' });
  });

  it('starts with the safe defaults and asks for two paths', () => {
    const cfg = defaultActionConfig('parallel') as unknown as Record<string, unknown>;
    expect(cfg).toEqual({ type: 'parallel', join: 'all', on_branch_error: 'fail' });
    expect(parallelProblems(cfg, 1).map((p) => p.field)).toEqual(['branches']);
  });

  it('validation reports a foreach with a bad mode or concurrency', () => {
    const node = (c: Record<string, unknown>) => ({ id: 'l', type: 'action', data: { nodeType: 'action', label: 'Loop', actionConfig: { type: 'foreach', items: { $from: 'input.x' }, max_iterations: 5, on_item_error: 'fail', collect: { $from: 'item' }, ...c } } });
    const fields = (c: Record<string, unknown>) => validateNode(node(c) as never, [{ id: 'e', source: 'l', target: 'x', data: { route: 'body' } }] as never).map((i) => i.field);
    expect(fields({ mode: 'sideways' })).toContain('mode');
    expect(fields({ mode: 'parallel', max_concurrency: 99 })).toContain('max_concurrency');
    expect(fields({ mode: 'parallel', max_concurrency: 3 })).not.toContain('max_concurrency');
  });
});
