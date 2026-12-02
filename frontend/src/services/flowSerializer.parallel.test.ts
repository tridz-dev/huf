import { describe, expect, it } from 'vitest';
import type { Flow, FlowNode } from '@/types/flow.types';
import type { BackendFlowGraph } from './flowApi';
import { deserializeFlow, serializeFlow } from './flowSerializer';

const graph = {
  schema_version: '1.0.0', profile: 'flow', fingerprint: 'x', entry: ['t'], contract: {},
  nodes: [
    { id: 't', type: 'trigger.webhook', config: { method: 'POST', secret: 's' }, next: 'p' },
    { id: 'p', type: 'parallel', config: { join: 'first_n', first_n: 1, on_branch_error: 'continue', max_concurrency: 2, branches: [['a1', 'a2'], ['b1']], custom_note: 'kept' }, next: 'after' },
    { id: 'a1', type: 'transform', config: { op: 'set' }, next: 'a2' },
    { id: 'a2', type: 'transform', config: { op: 'set' } },
    { id: 'b1', type: 'transform', config: { op: 'set' } },
    { id: 'after', type: 'output', config: {} },
  ],
} as unknown as BackendFlowGraph;

describe('parallel node round-trip', () => {
  it('loads as a parallel card with one body edge per branch and saves back unchanged', () => {
    const flow = deserializeFlow('f', 'F', 'Draft', graph);
    const node = flow.nodes.find((n) => n.id === 'p') as FlowNode;
    expect(node.data.actionConfig).toEqual({ type: 'parallel', join: 'first_n', first_n: 1, on_branch_error: 'continue', max_concurrency: 2, custom_note: 'kept' });
    const bodies = flow.edges.filter((e) => e.source === 'p' && e.data?.route === 'body');
    expect(bodies.map((e) => [e.target, e.id])).toEqual([['a1', 'p:body#0->a1'], ['b1', 'p:body#1->b1']]);

    const out = serializeFlow(flow as Flow).nodes.find((n) => n.id === 'p')!;
    expect(out.type).toBe('parallel');
    expect(out.next).toBe('after');
    expect(out.config).toEqual(graph.nodes[1].config);
  });

  it('keeps branch order when the body edges are listed out of order', () => {
    const flow = deserializeFlow('f', 'F', 'Draft', graph);
    flow.edges.reverse();
    const out = serializeFlow(flow as Flow).nodes.find((n) => n.id === 'p')!;
    expect((out.config as { branches: string[][] }).branches).toEqual([['a1', 'a2'], ['b1']]);
  });

  it('does not store branches in canvas config', () => {
    const flow = deserializeFlow('f', 'F', 'Draft', graph);
    const node = flow.nodes.find((n) => n.id === 'p') as FlowNode;
    expect(node.data.actionConfig).not.toHaveProperty('branches');
  });
});

describe('foreach parallel mode round-trip', () => {
  it('keeps mode and max_concurrency on a loop', () => {
    const g = {
      schema_version: '1.0.0', profile: 'flow', fingerprint: 'x', entry: ['t'], contract: {},
      nodes: [
        { id: 't', type: 'trigger.webhook', config: { method: 'POST', secret: 's' }, next: 'l' },
        { id: 'l', type: 'foreach', config: { items: { $from: 'input.xs' }, max_iterations: 10, on_item_error: 'skip', mode: 'parallel', max_concurrency: 3, body: ['b'] }, next: 'o' },
        { id: 'b', type: 'transform', config: { op: 'set' } },
        { id: 'o', type: 'output', config: {} },
      ],
    } as unknown as BackendFlowGraph;
    const flow = deserializeFlow('f', 'F', 'Draft', g);
    const out = serializeFlow(flow as Flow).nodes.find((n) => n.id === 'l')!;
    expect(out.config).toMatchObject({ mode: 'parallel', max_concurrency: 3, on_item_error: 'skip', body: ['b'] });
  });
});
