import { call, db } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

export interface EvalDataset {
  name: string;
  dataset_name?: string;
  status?: string;
  target_agent?: string;
  case_count?: number;
  modified?: string;
}

export interface EvalCase {
  name: string;
  case_id?: string;
  enabled?: 0 | 1;
  input_prompt?: string;
  expected_output?: string;
  expected_tool_calls_json?: string;
  tags?: string;
}

export interface EvalRun {
  name: string;
  dataset?: string;
  agent?: string;
  status?: string;
  baseline_run?: string;
  case_total?: number;
  case_passed?: number;
  case_failed?: number;
  case_errored?: number;
  pass_rate?: number;
  total_cost?: number;
  latency_p50_ms?: number;
  latency_p95_ms?: number;
  config_hash?: string;
  creation?: string;
}

export interface EvalResult {
  name: string;
  case?: string;
  status?: string;
  agent_run?: string;
  latency_ms?: number;
  cost?: number;
  actual_output?: string;
  actual_tool_calls_json?: string;
  failure_reasons_json?: string;
}

export interface ImportReport {
  [key: string]: unknown;
  errors?: unknown[];
}

export type CompareKind = 'regression' | 'fixed' | 'unchanged' | 'new' | 'removed';

export interface CompareRow {
  case: string;
  a?: EvalResult;
  b?: EvalResult;
  kind: CompareKind;
}

const DATASET = 'Evaluation Dataset';
const CASE = 'Evaluation Case';
const RUN = 'Evaluation Run';
const RESULT = 'Evaluation Result';

export const isPass = (r?: EvalResult) => r?.status === 'Pass';

/** Pure: pair results of run A (baseline) and B (candidate) by case. */
export function compareResults(a: EvalResult[], b: EvalResult[]): CompareRow[] {
  const am = new Map(a.map((r) => [r.case ?? r.name, r]));
  const bm = new Map(b.map((r) => [r.case ?? r.name, r]));
  const keys = Array.from(new Set([...am.keys(), ...bm.keys()])).sort();
  return keys.map((k) => {
    const ra = am.get(k);
    const rb = bm.get(k);
    let kind: CompareKind = 'unchanged';
    if (!ra) kind = 'new';
    else if (!rb) kind = 'removed';
    else if (isPass(ra) && !isPass(rb)) kind = 'regression';
    else if (!isPass(ra) && isPass(rb)) kind = 'fixed';
    return { case: k, a: ra, b: rb, kind };
  });
}

export async function getEvalDatasets(): Promise<EvalDataset[]> {
  try {
    return (await db.getDocList(DATASET, {
      fields: ['name', 'dataset_name', 'status', 'target_agent', 'case_count', 'modified'],
      orderBy: { field: 'modified', order: 'desc' },
      limit: 100,
    })) as EvalDataset[];
  } catch (e) {
    return handleFrappeError(e, 'Error fetching evaluation datasets');
  }
}

export async function getEvalCases(dataset: string): Promise<EvalCase[]> {
  try {
    return (await db.getDocList(CASE, {
      fields: ['name', 'case_id', 'enabled', 'input_prompt', 'expected_output', 'expected_tool_calls_json', 'tags'],
      filters: [['dataset', '=', dataset]],
      orderBy: { field: 'case_id', order: 'asc' },
      limit: 1000,
    })) as EvalCase[];
  } catch (e) {
    return handleFrappeError(e, 'Error fetching evaluation cases');
  }
}

export async function getEvalRuns(dataset?: string): Promise<EvalRun[]> {
  try {
    return (await db.getDocList(RUN, {
      fields: [
        'name', 'dataset', 'agent', 'status', 'baseline_run', 'case_total', 'case_passed',
        'case_failed', 'case_errored', 'pass_rate', 'total_cost', 'latency_p50_ms',
        'latency_p95_ms', 'config_hash', 'creation',
      ],
      filters: dataset ? [['dataset', '=', dataset]] : [],
      orderBy: { field: 'creation', order: 'desc' },
      limit: 100,
    })) as EvalRun[];
  } catch (e) {
    return handleFrappeError(e, 'Error fetching evaluation runs');
  }
}

export async function getEvalResults(run: string): Promise<EvalResult[]> {
  try {
    return (await db.getDocList(RESULT, {
      fields: [
        'name', 'case', 'status', 'agent_run', 'latency_ms', 'cost', 'actual_output',
        'actual_tool_calls_json', 'failure_reasons_json',
      ],
      filters: [['evaluation_run', '=', run]],
      limit: 1000,
    })) as EvalResult[];
  } catch (e) {
    return handleFrappeError(e, 'Error fetching evaluation results');
  }
}

/** Dry-run by default; pass dryRun=false to commit. */
export async function importEvalDataset(args: {
  dataset: string;
  fmt: 'csv' | 'json';
  content: string;
  mode?: string;
  dryRun?: boolean;
}): Promise<ImportReport> {
  try {
    const res = await call.post('huf.ai.evals.api.import_dataset', {
      dataset: args.dataset,
      fmt: args.fmt,
      content: args.content,
      mode: args.mode ?? 'upsert',
      dry_run: args.dryRun === false ? 0 : 1,
    });
    return (res?.message ?? {}) as ImportReport;
  } catch (e) {
    return handleFrappeError(e, 'Error importing evaluation dataset');
  }
}
