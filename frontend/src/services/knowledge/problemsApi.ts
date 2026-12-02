import { call } from '@/lib/frappe-sdk';

export type ProblemKind = 'failed' | 'stalled' | 'source';

export interface ProblemRow {
  id: string;
  document: string;
  source: string;
  source_label: string;
  reason: string;
  agents: string[];
  modified: string;
}

export interface ProblemGroupData {
  id: string;
  kind: ProblemKind;
  title: string;
  detail: string;
  unit: 'documents' | 'sources';
  count: number;
  action: { type: 'retry' | 'open'; label: string } | null;
  rows: ProblemRow[];
  agents: string[];
}

export interface ProblemTotals {
  failed_documents: number;
  stalled: number;
  misconfigured: number;
  agents_affected: number;
  problems: number;
}

export interface ProblemsData {
  groups: ProblemGroupData[];
  totals: ProblemTotals;
}

const API = 'huf.ai.knowledge.api.problems';
const unwrap = <T,>(res: unknown): T => ((res as { message?: T }).message ?? res) as T;

export async function getProblems(expand = ''): Promise<ProblemsData> {
  return unwrap<ProblemsData>(await call.get(`${API}.get_problems`, { expand }));
}

export async function getProblemCount(): Promise<number> {
  return Number(unwrap<number>(await call.get(`${API}.get_problem_count`))) || 0;
}

/** Retry failed and stalled documents: one group, or all of them when ``group`` is empty. */
export async function retryProblems(group = ''): Promise<{ retried: number; skipped: number }> {
  return unwrap(await call.post(`${API}.retry_problems`, { group }));
}

export interface ConnectionResult {
  ok: boolean;
  ms: number;
  message: string;
}

export async function testConnection(values: Record<string, unknown>): Promise<ConnectionResult> {
  return unwrap(await call.post('huf.ai.knowledge.api.connection.test_connection', { values: JSON.stringify(values) }));
}
