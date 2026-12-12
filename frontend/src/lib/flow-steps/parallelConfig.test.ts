import { describe, expect, it } from 'vitest';
import { parallelProblems } from './parallelConfig';

const msgs = (cfg: Record<string, unknown>, paths: number) => parallelProblems(cfg, paths).map((p) => p.message);

describe('parallelProblems', () => {
  it('accepts a sane parallel step', () => {
    expect(msgs({ join: 'all', on_branch_error: 'fail' }, 2)).toEqual([]);
    expect(msgs({ join: 'first_n', first_n: 2, max_concurrency: 10 }, 3)).toEqual([]);
  });

  it('asks for at least two paths', () => {
    expect(msgs({}, 1)).toEqual(['Add at least two paths to run at once.']);
  });

  it('checks first_n against the number of paths', () => {
    expect(msgs({ join: 'first_n' }, 2)).toEqual(['Enter a whole number from 1 to 2.']);
    expect(msgs({ join: 'first_n', first_n: 3 }, 2)).toEqual(['Enter a whole number from 1 to 2.']);
    expect(msgs({ join: 'first_n', first_n: 1.5 }, 2)).toEqual(['Enter a whole number from 1 to 2.']);
  });

  it('rejects unknown join, error and concurrency values', () => {
    expect(msgs({ join: 'most' }, 2)).toEqual(['Choose when the step is done: all, any or first N.']);
    expect(msgs({ on_branch_error: 'retry' }, 2)).toEqual(['Choose what happens when a path fails.']);
    expect(msgs({ max_concurrency: 0 }, 2)).toEqual(['Enter a whole number from 1 to 10.']);
    expect(msgs({ max_concurrency: 11 }, 2)).toEqual(['Enter a whole number from 1 to 10.']);
  });
});
