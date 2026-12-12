import type { DiscrepancyField, PriceDiscrepancy, PriceSourceKind } from '@/services/billing/priceChecksApi';

const FIELD_LABELS: Record<DiscrepancyField, string> = {
  input: 'Input',
  output: 'Output',
  cache_read: 'Cache read',
  cache_write: 'Cache write',
};

const SOURCE_LABELS: Record<PriceSourceKind, string> = {
  custom: 'Custom price',
  genai_prices: 'genai-prices',
  litellm: 'LiteLLM',
  models_dev: 'models.dev',
};

export const fieldLabel = (f: DiscrepancyField) => FIELD_LABELS[f] ?? f;
export const sourceLabel = (s: PriceSourceKind) => SOURCE_LABELS[s] ?? s;

export function formatRate(rate: number | null | undefined): string {
  return rate == null ? 'Not set' : `$${rate}`;
}

/** "active price is 0" replaces the percentage when the active rate is 0 or missing. */
export function differenceLabel(row: Pick<PriceDiscrepancy, 'active_zero' | 'diff_pct'>): string {
  if (row.active_zero) return 'active price is 0';
  if (row.diff_pct == null) return '—';
  return row.diff_pct >= 99999 ? '99999%+' : `${Number(row.diff_pct.toFixed(1))}%`;
}
