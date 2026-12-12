// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import schema from '../../../../huf/ai/graph/graph_ir.schema.json';
import { PARALLEL_MAX_CONCURRENCY, parallelProblems } from '../flow-steps/parallelConfig';
import { validateNode, type NodeLike } from '../flow-graph/flowValidation';

// Table tests for the parallel / loop settings the UI accepts. The server owns the same rules
// (huf/ai/graph/tests/test_parallel_checks_edges.py, test_graph_ir_max_concurrency_wording.py); this file keeps the
// frontend copy of the range and the schema wording from drifting apart.

type Def = { properties?: Record<string, any>; allOf?: Def[]; oneOf?: Def[] };
const defs = (schema as any).$defs as Record<string, Def>;

function configProps(def: string): Record<string, any> {
  const walk = (o: any): Record<string, any> | null => {
    if (o && typeof o === 'object') {
      if (o.properties && 'max_concurrency' in o.properties) return o.properties;
      for (const v of Object.values(o)) {
        const found = walk(v);
        if (found) return found;
      }
    }
    return null;
  };
  const found = walk(defs[def]);
  if (!found) throw new Error(`${def} has no max_concurrency`);
  return found;
}

const fields = (cfg: Record<string, unknown>, paths = 2) => parallelProblems(cfg, paths).map((p) => p.field);

describe('parallelProblems: max_concurrency matrix', () => {
  it.each([1, 2, 5, 10])('accepts %s', (v) => {
    expect(fields({ max_concurrency: v })).toEqual([]);
  });

  it.each([
    ['zero', 0],
    ['negative', -1],
    ['eleven', 11],
    ['fraction', 1.5],
    ['NaN', Number.NaN],
    ['Infinity', Number.POSITIVE_INFINITY],
    ['empty string', ''],
    ['numeric string', '3'],
    ['null', null],
    ['boolean', true],
  ])('rejects %s', (_label, v) => {
    expect(fields({ max_concurrency: v })).toEqual(['max_concurrency']);
  });

  it('treats an absent or undefined value as "not set"', () => {
    expect(fields({})).toEqual([]);
    expect(fields({ max_concurrency: undefined })).toEqual([]);
  });

  it('message names the same range as the constant', () => {
    expect(parallelProblems({ max_concurrency: 0 }, 2)[0].message).toBe(`Enter a whole number from 1 to ${PARALLEL_MAX_CONCURRENCY}.`);
  });
});

describe('parallelProblems: first_n and paths', () => {
  it.each([
    [2, 2, []],
    [1, 3, []],
    [3, 3, []],
    [4, 3, ['first_n']],
    [0, 3, ['first_n']],
    [-1, 3, ['first_n']],
    [Number.NaN, 3, ['first_n']],
    [undefined, 3, ['first_n']],
    ['2', 3, ['first_n']],
  ])('first_n %s with %s paths -> %j', (n, paths, expected) => {
    expect(fields({ join: 'first_n', first_n: n }, paths as number)).toEqual(expected);
  });

  it('ignores first_n when the join is not first_n', () => {
    expect(fields({ join: 'all', first_n: 99 })).toEqual([]);
  });

  it('reports every problem once, in a stable order', () => {
    expect(fields({ join: 'first_n', first_n: 9, on_branch_error: 'x', max_concurrency: 0 }, 1)).toEqual([
      'branches',
      'first_n',
      'on_branch_error',
      'max_concurrency',
    ]);
  });

  it('on_branch_error and join accept only the schema enums', () => {
    const props = configProps('ParallelNode');
    for (const join of props.join.enum) expect(fields({ join, first_n: join === 'first_n' ? 1 : undefined })).toEqual([]);
    for (const e of props.on_branch_error.enum) expect(fields({ on_branch_error: e })).toEqual([]);
    expect(fields({ join: 'ALL' })).toEqual(['join']);
    expect(fields({ on_branch_error: 'skip' })).toEqual(['on_branch_error']);
  });
});

describe('frontend range matches the schema', () => {
  it('PARALLEL_MAX_CONCURRENCY equals the foreach schema maximum and the stated limit', () => {
    const spec = configProps('ForeachNode').max_concurrency;
    expect(spec.maximum).toBe(PARALLEL_MAX_CONCURRENCY);
    expect(spec.minimum).toBe(1);
    expect(spec.description).toContain(`at most ${PARALLEL_MAX_CONCURRENCY}`);
  });

  it('the Procedure parallel field is documented as reserved and the schema sets no maximum for it', () => {
    const spec = configProps('ParallelNode').max_concurrency;
    expect(spec.description).toContain('Procedure profile: reserved, no effect today');
    expect(spec.maximum).toBeUndefined();
  });

  it('Flow-only wording is not used for the Procedure-visible parallel node description', () => {
    const text: string = configProps('ParallelNode').branches.description;
    expect(text).toContain('one after another');
    expect(text).not.toMatch(/at the same time|simultaneous/i);
  });
});

const loop = (cfg: Record<string, unknown>): NodeLike => ({
  id: 'l',
  data: { label: 'Loop', nodeType: 'action', actionConfig: { type: 'foreach', items: { $from: 'a' }, max_iterations: 5, on_item_error: 'fail', collect: { $from: 'a' }, ...cfg } },
});
const concIssues = (cfg: Record<string, unknown>) =>
  validateNode(loop(cfg), []).filter((i) => i.field === 'max_concurrency').map((i) => i.message);

describe('flowValidation: loop max_concurrency', () => {
  it.each([1, 4, 10])('parallel loop accepts %s', (v) => {
    expect(concIssues({ mode: 'parallel', max_concurrency: v })).toEqual([]);
  });

  it.each([0, 11, -3, 2.5, Number.NaN])('parallel loop rejects %s', (v) => {
    expect(concIssues({ mode: 'parallel', max_concurrency: v })).toEqual(['Enter a whole number from 1 to 10.']);
  });

  it('parallel loop without a value is fine (server default 4)', () => {
    expect(concIssues({ mode: 'parallel' })).toEqual([]);
  });

  it('unknown mode is reported', () => {
    const issues = validateNode(loop({ mode: 'fast' }), []).map((i) => i.field);
    expect(issues).toContain('mode');
  });

  it('a sequential loop does not check max_concurrency (the loop form clears it on switch)', () => {
    // Characterisation: the schema range applies in any mode, the UI only checks it in parallel mode.
    expect(concIssues({ mode: 'sequential', max_concurrency: 99 })).toEqual([]);
  });
});
