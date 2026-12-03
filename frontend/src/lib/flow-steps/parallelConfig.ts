/** Checks for the Run in parallel step's settings (pure; used by ParallelForm and tests). */

/** Largest concurrency a parallel step may ask for (mirrors HARD_MAX_CONCURRENCY on the server). */
export const PARALLEL_MAX_CONCURRENCY = 10;

export type ParallelProblem = { field: string; message: string };

const JOINS = ['all', 'any', 'first_n'] as const;
const ON_ERROR = ['fail', 'continue'] as const;

const isWhole = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v);

/**
 * What is wrong with a parallel step's settings, in plain words. `branchCount` is the number of paths leaving the
 * step on the canvas. Pure: the form shows these under the controls and the save path can reuse them.
 */
export function parallelProblems(cfg: Record<string, unknown>, branchCount: number): ParallelProblem[] {
  const problems: ParallelProblem[] = [];
  if (branchCount < 2) problems.push({ field: 'branches', message: 'Add at least two paths to run at once.' });
  if (cfg.join !== undefined && !(JOINS as readonly unknown[]).includes(cfg.join)) {
    problems.push({ field: 'join', message: 'Choose when the step is done: all, any or first N.' });
  }
  if (cfg.join === 'first_n') {
    const n = cfg.first_n;
    if (!isWhole(n) || n < 1 || n > Math.max(1, branchCount)) {
      problems.push({ field: 'first_n', message: `Enter a whole number from 1 to ${Math.max(1, branchCount)}.` });
    }
  }
  if (cfg.on_branch_error !== undefined && !(ON_ERROR as readonly unknown[]).includes(cfg.on_branch_error)) {
    problems.push({ field: 'on_branch_error', message: 'Choose what happens when a path fails.' });
  }
  const conc = cfg.max_concurrency;
  if (conc !== undefined && (!isWhole(conc) || conc < 1 || conc > PARALLEL_MAX_CONCURRENCY)) {
    problems.push({ field: 'max_concurrency', message: `Enter a whole number from 1 to ${PARALLEL_MAX_CONCURRENCY}.` });
  }
  return problems;
}
