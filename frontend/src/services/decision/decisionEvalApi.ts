import { useCallback, useEffect, useRef, useState } from 'react';
import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

/**
 * Evaluation API client (contract 2.7). Types live here until the shared
 * `decision.types.ts` owner promotes them.
 */

export type QuestionKind = 'select' | 'judge' | 'score';

export interface EvalSetSummary {
  name: string;
  title: string;
  policy: string;
  case_count: number;
  modified: string;
  last_run: string | null;
  last_accuracy: number | null;
}

export interface EvalCase {
  state_json: string;
  candidates_json?: string | null;
  expected_json: string;
  tags?: string | null;
  weight?: number | null;
  label_source_ref?: string | null;
  note?: string | null;
}

export interface EvalSet {
  name: string;
  title: string;
  policy: string;
  description: string;
  label_source: string;
  case_count: number;
  modified: string;
  cases: EvalCase[];
  /** Question id to kind, from the policy's current definition. */
  questions: Record<string, QuestionKind>;
}

export interface EvalSetDraft {
  name?: string;
  title: string;
  policy: string;
  description?: string;
  label_source?: string;
  cases: EvalCase[];
}

export interface EvalImportError {
  row: number;
  column: string;
  message: string;
}

export interface EvalImportResult {
  imported: number;
  errors: EvalImportError[];
  case_count: number;
}

export interface CasesFromCallsFilters {
  surface?: string;
  resolved_deployment?: string;
  origin_type?: string;
  from_date?: string;
  to_date?: string;
  limit?: number;
}

export interface CasesFromCallsResult {
  cases: EvalCase[];
  skipped: number;
  scanned: number;
}

export type EvalRunStatus = 'Queued' | 'Running' | 'Done' | 'Failed' | 'Cancelled';

export interface EvalLabelStats {
  precision: number | null;
  recall: number | null;
  f1: number | null;
  support: number;
}

export interface EvalQuestionMetrics {
  type: QuestionKind;
  n: number;
  accuracy: number | null;
  macro_f1?: number | null;
  mae?: number | null;
  confusion?: Record<string, Record<string, number>>;
  per_label?: Record<string, EvalLabelStats>;
}

export interface EvalCalibrationBin {
  lo: number;
  hi: number;
  count: number;
  mean_conf: number | null;
  accuracy: number | null;
}

export interface EvalCalibration {
  bins: EvalCalibrationBin[];
  ece: number | null;
  brier: number | null;
}

export interface EvalDeploymentMetrics {
  n_cases: number;
  accuracy: number | null;
  macro_f1: number | null;
  mae: number | null;
  abstain_rate: number | null;
  error_rate: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  total_cost: number;
  cost_per_correct: number | null;
  per_question: Record<string, EvalQuestionMetrics>;
  calibration: EvalCalibration;
}

export type EvalMetricKey =
  | 'accuracy'
  | 'macro_f1'
  | 'mae'
  | 'abstain_rate'
  | 'error_rate'
  | 'p50_latency_ms'
  | 'p95_latency_ms'
  | 'total_cost'
  | 'cost_per_correct';

export interface EvalPerQuestionResult {
  kind: QuestionKind;
  expected: unknown;
  actual: unknown;
  confidence: number | null;
  correct: boolean;
  abs_err: number | null;
}

export interface EvalResultRow {
  case_idx: number;
  deployment: string;
  outcome: 'answered' | 'abstained' | 'error' | 'not_recomputable';
  correct: boolean;
  /** Why this result is a failure, decided by the backend with the same rules as the metrics. */
  failure_kind: 'wrong' | 'undecided' | 'error' | null;
  /** True when recompute could not rebuild this result; it is left out of the metrics. */
  not_recomputable?: boolean;
  score: number | null;
  latency_ms: number | null;
  cost: number | null;
  decision_call: string | null;
  error_code: string | null;
  answer: Record<string, unknown>;
  per_question: Record<string, EvalPerQuestionResult>;
}

export interface EvalCaseSummary {
  state: Record<string, unknown> | null;
  expected: Record<string, unknown> | null;
  candidates: Array<{ id: string; description?: string }> | null;
  tags: string;
  weight: number;
}

export interface EvalRun {
  name: string;
  eval_set: string;
  policy: string;
  policy_version: number | null;
  deployments: string[];
  status: EvalRunStatus;
  started_at: string | null;
  finished_at: string | null;
  progress: { done: number; total: number };
  error: string | null;
  set_changed: boolean;
  metrics: { by_deployment: Record<string, EvalDeploymentMetrics>; deployments: string[] };
  results: EvalResultRow[];
  cases: EvalCaseSummary[];
}

export interface EvalRunSummary {
  name: string;
  eval_set: string;
  policy: string;
  policy_version: number | null;
  status: EvalRunStatus;
  deployments: string[];
  started_at: string | null;
  finished_at: string | null;
  progress_done: number;
  progress_total: number;
  creation: string | null;
}

export interface EvalCompareRow {
  run: string;
  deployment: string;
  policy_version: number | null;
  metrics: Record<EvalMetricKey, number | null> & { n_cases: number | null };
  /** Difference from the first run; null for the baseline row. */
  deltas: Record<EvalMetricKey, number | null> | null;
}

export interface EvalCompare {
  runs: Array<{
    name: string;
    eval_set: string;
    policy_version: number | null;
    deployments: string[];
    status: EvalRunStatus;
    finished_at: string | null;
  }>;
  rows: EvalCompareRow[];
  same_set: boolean;
  fingerprint_match: boolean;
  case_diffs: Array<{ case_idx: number; deployment: string; by_run: Record<string, boolean> }>;
}

export interface EvalTrendPoint {
  run: string;
  finished_at: string | null;
  policy_version: number | null;
  deployment: string;
  accuracy: number | null;
  p95_latency_ms: number | null;
  total_cost: number | null;
}

const BASE = 'huf.ai.decision.api.eval_sets';

async function getMessage<T>(method: string, params: Record<string, unknown>, label: string): Promise<T> {
  try {
    const result = await call.get(`${BASE}.${method}`, params);
    return result.message as T;
  } catch (error) {
    handleFrappeError(error, label);
    throw error;
  }
}

async function postMessage<T>(method: string, params: Record<string, unknown>, label: string): Promise<T> {
  try {
    const result = await call.post(`${BASE}.${method}`, params);
    return result.message as T;
  } catch (error) {
    handleFrappeError(error, label);
    throw error;
  }
}

export async function listEvalSets(policy?: string): Promise<EvalSetSummary[]> {
  const result = await getMessage<{ sets: EvalSetSummary[] }>('list_eval_sets', { policy }, 'Error loading eval sets');
  return result.sets;
}

export function getEvalSet(name: string): Promise<EvalSet> {
  return getMessage<EvalSet>('get_eval_set', { name }, 'Error loading eval set');
}

export function saveEvalSet(doc: EvalSetDraft): Promise<{ name: string; case_count: number }> {
  return postMessage('save_eval_set', { doc: JSON.stringify(doc) }, 'Error saving eval set');
}

export function deleteEvalSet(name: string): Promise<{ name: string }> {
  return postMessage('delete_eval_set', { name }, 'Error deleting eval set');
}

export function importCases(
  evalSet: string,
  rows: string,
  mode: 'append' | 'replace'
): Promise<EvalImportResult> {
  return postMessage('import_cases', { eval_set: evalSet, rows, mode }, 'Error importing cases');
}

export function casesFromCalls(policy: string, filters: CasesFromCallsFilters): Promise<CasesFromCallsResult> {
  return getMessage('cases_from_calls', { policy, filters: JSON.stringify(filters) }, 'Error loading calls');
}

export async function startEvalRun(
  evalSet: string,
  deployments: string[],
  policyVersion?: number
): Promise<string> {
  const result = await postMessage<{ eval_run: string }>(
    'start_eval_run',
    { eval_set: evalSet, deployments: JSON.stringify(deployments), policy_version: policyVersion },
    'Error starting eval run'
  );
  return result.eval_run;
}

export function getEvalRun(name: string): Promise<EvalRun> {
  return getMessage<EvalRun>('get_eval_run', { name }, 'Error loading eval run');
}

export async function listEvalRuns(params: { eval_set?: string; policy?: string; limit?: number } = {}): Promise<EvalRunSummary[]> {
  const result = await getMessage<{ runs: EvalRunSummary[] }>('list_eval_runs', params, 'Error loading eval runs');
  return result.runs;
}

export function compareEvalRuns(names: string[]): Promise<EvalCompare> {
  return getMessage<EvalCompare>('compare_eval_runs', { names: JSON.stringify(names) }, 'Error comparing eval runs');
}

export function cancelEvalRun(name: string): Promise<{ eval_run: string; status: EvalRunStatus }> {
  return postMessage('cancel_eval_run', { name }, 'Error cancelling eval run');
}

export async function getEvalTrend(evalSet: string): Promise<EvalTrendPoint[]> {
  const result = await getMessage<{ points: EvalTrendPoint[] }>('get_eval_trend', { eval_set: evalSet }, 'Error loading trend');
  return result.points;
}

export const ACTIVE_STATUSES: EvalRunStatus[] = ['Queued', 'Running'];
const POLL_MS = 2000;

/** Loads a run and polls every 2 seconds while it is Queued or Running. */
export function useEvalRun(name: string | undefined) {
  const [run, setRun] = useState<EvalRun | null>(null);
  const [loading, setLoading] = useState(Boolean(name));
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();

  const load = useCallback(async () => {
    if (!name) return;
    try {
      const next = await getEvalRun(name);
      setRun(next);
      setError(null);
      if (ACTIVE_STATUSES.includes(next.status)) {
        timer.current = setTimeout(() => void load(), POLL_MS);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the run');
    } finally {
      setLoading(false);
    }
  }, [name]);

  useEffect(() => {
    setLoading(Boolean(name));
    void load();
    return () => clearTimeout(timer.current);
  }, [name, load]);

  return { run, loading, error, reload: load };
}
