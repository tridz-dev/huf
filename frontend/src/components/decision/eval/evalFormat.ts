import type { Tone } from '@/components/patterns/tones';
import type { EvalDeploymentMetrics, EvalMetricKey, EvalRunStatus } from '@/services/decision/decisionEvalApi';
import './evalMetricTypes';

export const NONE_LABEL = '__none__';
/** Confusion-matrix column for answers the call left undecided. */
export const ABSTAIN_LABEL = '__undecided__';

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '–';
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '–';
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`;
}

export function formatCost(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '–';
  if (value === 0) return '$0';
  return value < 0.01 ? `$${value.toFixed(6)}` : `$${value.toFixed(4)}`;
}

export function formatNumber(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '–';
  return value.toFixed(digits);
}

export function toneForRunStatus(status: EvalRunStatus): Tone {
  switch (status) {
    case 'Done':
      return 'ready';
    case 'Running':
      return 'live';
    case 'Failed':
      return 'error';
    case 'Cancelled':
      return 'off';
    default:
      return 'neutral';
  }
}

export function pillForRunStatus(status: EvalRunStatus): 'pill-success' | 'pill-info' | 'pill-danger' | 'pill-neutral' {
  switch (status) {
    case 'Done':
      return 'pill-success';
    case 'Running':
      return 'pill-info';
    case 'Failed':
      return 'pill-danger';
    default:
      return 'pill-neutral';
  }
}

export function displayLabel(label: string): string {
  if (label === NONE_LABEL) return 'No answer';
  return label === ABSTAIN_LABEL ? 'Undecided' : label;
}

/** Whether a higher value of this metric is an improvement. */
export const HIGHER_IS_BETTER: Record<EvalMetricKey, boolean> = {
  accuracy: true,
  macro_f1: true,
  mae: false,
  abstain_rate: false,
  error_rate: false,
  p50_latency_ms: false,
  p95_latency_ms: false,
  total_cost: false,
  cost_per_correct: false,
};

export const METRIC_LABELS: Record<EvalMetricKey, string> = {
  accuracy: 'Accuracy',
  macro_f1: 'Macro F1',
  mae: 'MAE',
  abstain_rate: 'Undecided',
  error_rate: 'Errors',
  p50_latency_ms: 'p50',
  p95_latency_ms: 'p95',
  total_cost: 'Total cost',
  cost_per_correct: 'Cost per correct',
};

export function formatMetric(key: EvalMetricKey, value: number | null | undefined): string {
  switch (key) {
    case 'accuracy':
    case 'macro_f1':
    case 'abstain_rate':
    case 'error_rate':
      return formatPercent(value);
    case 'mae':
      return formatNumber(value);
    case 'p50_latency_ms':
    case 'p95_latency_ms':
      return formatMs(value);
    default:
      return formatCost(value);
  }
}

/** A delta as signed text plus the tone of the change (better, worse or flat). */
export function describeDelta(
  key: EvalMetricKey,
  delta: number | null | undefined
): { text: string; tone: Tone } {
  if (delta === null || delta === undefined || Number.isNaN(delta)) return { text: '–', tone: 'neutral' };
  if (Math.abs(delta) < 1e-9) return { text: 'no change', tone: 'neutral' };
  const sign = delta > 0 ? '+' : '−';
  const magnitude = Math.abs(delta);
  let text: string;
  if (key === 'accuracy' || key === 'macro_f1' || key === 'abstain_rate' || key === 'error_rate') {
    text = `${(magnitude * 100).toFixed(1)} pts`;
  } else {
    text = formatMetric(key, magnitude);
  }
  const better = HIGHER_IS_BETTER[key] ? delta > 0 : delta < 0;
  return { text: `${sign}${text}`, tone: better ? 'ready' : 'error' };
}

export const CSV_TEMPLATE =
  'state.text,expected.route,expected.urgent,candidates,tags,weight\n' +
  '"Refund not received",billing,yes,billing|sales,vip,1\n';

/** CSV header and a sample row for a policy's questions. */
export function buildCsvTemplate(questions: Record<string, string>, stateKeys: string[] = []): string {
  const ids = Object.keys(questions);
  if (ids.length === 0 && stateKeys.length === 0) return CSV_TEMPLATE;
  const sample = (kind: string) => (kind === 'judge' ? 'yes' : kind === 'score' ? '0.5' : 'label');
  const keys = stateKeys.length > 0 ? stateKeys : ['text'];
  const header = [...keys.map((k) => `state.${k}`), ...ids.map((id) => `expected.${id}`), 'tags', 'weight'].join(',');
  const row = [...keys.map(() => '"Example text"'), ...ids.map((id) => sample(questions[id])), '', '1'].join(',');
  return `${header}\n${row}\n`;
}

/** State keys a policy reads, from its binding paths (`$.ticket.subject` -> `ticket.subject`). */
export function stateKeysFromBindings(bindings: Array<{ path: string }> | undefined): string[] {
  const keys = (bindings ?? []).map((b) => b.path.replace(/^\$\.?/, '').replace(/^state\./, '')).filter(Boolean);
  return [...new Set(keys)];
}

export function safeParse<T>(raw: string | null | undefined, fallback: T): T {
  if (!raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

/** One-line summary of a JSON object for table cells. */
export function summarizeObject(value: unknown, max = 80): string {
  if (value === null || value === undefined) return '';
  if (typeof value !== 'object') return String(value);
  const text = Object.entries(value as Record<string, unknown>)
    .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(', ');
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

export interface CaseCounts {
  cases: number;
  answered: number | null;
  abstained: number | null;
  errored: number | null;
  correct: number | null;
}

/** Case counts for a deployment. Runs stored without counts derive them from the stored rates. */
export function caseCounts(row: EvalDeploymentMetrics): CaseCounts {
  const cases = row.n_cases;
  const abstained = row.n_abstained ?? (row.abstain_rate == null ? null : Math.round(row.abstain_rate * cases));
  const errored = row.n_errored ?? (row.error_rate == null ? null : Math.round(row.error_rate * cases));
  const answered = row.n_answered ?? (abstained == null || errored == null ? null : cases - abstained - errored);
  return { cases, answered, abstained, errored, correct: row.n_correct ?? null };
}

/** "3 of 12 cases"; the noun is pluralised unless the total is one. */
export function formatOf(part: number | null | undefined, total: number | null | undefined, noun: string): string {
  if (part == null || total == null) return `of ${total ?? '–'} ${noun}s`;
  return `${part} of ${total} ${total === 1 ? noun : `${noun}s`}`;
}

/** The share a metric is measured over, as text shown under its percentage. */
export function metricBasis(key: EvalMetricKey, row: EvalDeploymentMetrics): string | null {
  const c = caseCounts(row);
  switch (key) {
    case 'accuracy': {
      const text = c.correct == null ? `of ${c.cases} cases` : formatOf(c.correct, c.cases, 'case');
      const weighted = row.weight_total != null && row.weight_total !== c.cases;
      return weighted ? `${text}, weighted` : text;
    }
    case 'abstain_rate':
      return c.abstained == null ? null : formatOf(c.abstained, c.cases, 'case');
    case 'error_rate':
      return c.errored == null ? null : formatOf(c.errored, c.cases, 'case');
    case 'macro_f1': {
      const n = Object.keys(row.per_question ?? {}).length;
      return n ? `mean over ${n} ${n === 1 ? 'question' : 'questions'}` : null;
    }
    case 'cost_per_correct':
      return c.correct == null ? null : `${c.correct} correct`;
    default:
      return null;
  }
}

/** Version of the metric definitions this build reads. Matches METRICS_VERSION in the backend. */
export const CURRENT_METRICS_VERSION = 2;

/** The metric version a run was computed with; runs stored before versioning count as 1. */
export function metricsVersionOf(run: { metrics?: unknown }): number {
  const version = (run.metrics as { metrics_version?: number } | undefined)?.metrics_version;
  return typeof version === 'number' ? version : 1;
}

export interface QuestionCounts {
  total: number;
  answered: number;
  undecided: number;
  errored: number;
}

/**
 * One question's counts: answered (decided) + undecided + errored == total. Every number on the
 * report for a question (header, matrix, calibration note) reads from these fields only.
 */
export function questionCounts(detail: {
  n: number;
  n_answered?: number;
  n_decided?: number;
  n_undecided?: number;
  n_errored?: number;
}): QuestionCounts {
  const answered = detail.n_decided ?? detail.n_answered ?? detail.n;
  const undecided = detail.n_undecided ?? 0;
  const errored = detail.n_errored ?? Math.max(0, detail.n - answered - undecided);
  return { total: detail.n, answered, undecided, errored };
}

/** "11 answered · 0 undecided · 0 errored", the one wording for a set of counts. */
export function describeCounts(c: { answered: number | null; undecided: number | null; errored: number | null }): string {
  return `${c.answered ?? 0} answered · ${c.undecided ?? 0} undecided · ${c.errored ?? 0} errored`;
}
