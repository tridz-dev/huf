/**
 * Shared labels and formatting for LLM cost provenance.
 * `cost_source` / `cost_calculation_status` come from the Agent Run doctype.
 */

export type CostSource =
  | 'unknown'
  | 'provider_reported'
  | 'custom'
  | 'litellm'
  | 'genai_prices'
  | 'models_dev'
  | 'local_no_pricing'
  | 'mixed';

export type CostCalculationStatus = 'calculated' | 'unavailable' | 'failed';

export interface CostSourceInfo {
  label: string;
  description: string;
  variant: 'pill-success' | 'pill-warning' | 'pill-neutral' | 'pill-info';
}

export function getCostSourceInfo(source?: string | null, litellmVersion?: string | null): CostSourceInfo {
  switch (source) {
    case 'provider_reported':
      return {
        label: 'Provider-reported',
        description: 'Billed amount returned by the provider/gateway',
        variant: 'pill-success',
      };
    case 'custom':
      return { label: 'Custom price', description: 'Your override on the AI Model', variant: 'pill-info' };
    case 'litellm':
      return {
        label: 'LiteLLM price table',
        description: `LiteLLM's bundled price list${litellmVersion ? ` (v${String(litellmVersion).replace(/^v/, '')})` : ''}`,
        variant: 'pill-neutral',
      };
    case 'genai_prices':
      return {
        label: 'genai-prices list',
        description: 'Curated community price list, synced daily',
        variant: 'pill-neutral',
      };
    case 'models_dev':
      return {
        label: 'models.dev list',
        description: 'Community model catalogue used by opencode, synced daily',
        variant: 'pill-neutral',
      };
    case 'local_no_pricing':
      return { label: 'Local model', description: 'Self-hosted, no charge', variant: 'pill-neutral' };
    case 'mixed':
      return { label: 'Mixed', description: 'Different sources across tool rounds', variant: 'pill-info' };
    default:
      return {
        label: 'No price found',
        description: 'No price found for this model — cost not counted',
        variant: 'pill-warning',
      };
  }
}

/** Whether a run's cost is missing because no price could be determined. */
export function isUnpriced(
  cost: number | null | undefined,
  source?: string | null,
  status?: string | null,
): boolean {
  if (source === 'local_no_pricing') return false;
  const zero = !cost;
  if (source === 'unknown') return true;
  return (status === 'unavailable' || status === 'failed') && zero;
}

/** Format a USD amount with precision that keeps tiny costs readable. */
export function formatUsd(cost: number): string {
  const abs = Math.abs(cost);
  if (abs === 0) return '$0.00';
  if (abs >= 1) return `$${cost.toFixed(2)}`;
  if (abs >= 0.01) return `$${cost.toFixed(4)}`;
  // Below one cent keep ~4 significant digits, capped at 8 decimals.
  const decimals = Math.min(8, Math.max(4, 3 - Math.floor(Math.log10(abs))));
  return `$${cost.toFixed(decimals)}`;
}

export function formatCost(
  cost: number | null | undefined,
  source?: string | null,
  status?: string | null,
): string {
  if (isUnpriced(cost, source, status)) return 'Unpriced';
  if (source === 'local_no_pricing') return 'Free (local)';
  if (typeof cost !== 'number') return 'Not available';
  // Some rounds priced, some not: the amount is a lower bound.
  if ((status === 'unavailable' || status === 'failed') && cost > 0) return `≥ ${formatUsd(cost)} (partial)`;
  return formatUsd(cost);
}

export const UNPRICED_RUNS_HINT =
  'Runs whose model has no known price. Their cost is not included in the total. Set a custom price on the AI Model to include them.';

/** Props for MetricGauge's note, or an empty object when every run was priced. */
export function unpricedNoteProps(unpricedRuns?: number | null): { note?: string; noteInfo?: string } {
  if (!unpricedRuns || unpricedRuns <= 0) return {};
  return { note: `· ${unpricedRuns.toLocaleString()} unpriced`, noteInfo: UNPRICED_RUNS_HINT };
}
