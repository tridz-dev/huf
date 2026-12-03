import { apiCall } from '@/lib/api';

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
export async function getProblems(expand = ''): Promise<ProblemsData> {
  return apiCall<ProblemsData>(`${API}.get_problems`, { expand }, { verb: 'GET' });
}

export async function getProblemCount(): Promise<number> {
  return Number(await apiCall<number>(`${API}.get_problem_count`, undefined, { verb: 'GET' })) || 0;
}

/** Retry failed and stalled documents: one group, or all of them when ``group`` is empty. */
export async function retryProblems(group = ''): Promise<{ retried: number; skipped: number }> {
  return apiCall(`${API}.retry_problems`, group ? { group } : { confirm_all: 1 });
}

export interface ConnectionResult {
  ok: boolean;
  ms: number;
  message: string;
}

export async function testConnection(values: Record<string, unknown>): Promise<ConnectionResult> {
  return apiCall('huf.ai.knowledge.api.connection.test_connection', { values: JSON.stringify(values) });
}
