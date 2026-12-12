/**
 * Plain-language notes on where a cost number came from and how far to trust it.
 * Pure helpers; the CostSourceNote component renders what they return.
 */

export type SourceNoteKind = 'estimated' | 'custom' | 'provider_reported' | 'mixed' | 'missing' | 'local' | 'unpriced';

export interface DiscountInfo {
  applied?: boolean;
  type?: string | null;
  percent?: number | null;
  rule_ref?: string | null;
}

export interface CostSourceInput {
  /** `cost_source` on the run: custom, genai_prices, litellm, models_dev, provider_reported, mixed ... */
  source?: string | null;
  /** Snapshot `price_list` label (for example "genai-prices"). */
  priceList?: string | null;
  /** Snapshot `price_list_synced_at`. */
  priceListSyncedAt?: string | null;
  /** Snapshot `pricing_version` ("litellm==1.83.0", "custom", ...). */
  pricingVersion?: string | null;
  /** Snapshot `priced_at`; the "updated" date for a custom price. */
  pricedAt?: string | null;
  /** Provider name, for provider-reported amounts. */
  provider?: string | null;
  discount?: DiscountInfo | null;
  /** False for older runs that carry no price snapshot; leave unset only when unknown. */
  hasSnapshot?: boolean;
  /** Snapshot `price_source_level`; "provider_reported" marks a billed amount. */
  level?: string | null;
}

export interface SourceNote {
  kind: SourceNoteKind;
  text: string;
  /** Short label for badge variants. */
  label: string;
  /** "Includes {rule} discount ({pct}%)." when a negotiated discount was applied. */
  discountText: string | null;
}

const LIST_LABELS: Record<string, string> = {
  genai_prices: 'genai-prices',
  litellm: 'LiteLLM',
  models_dev: 'models.dev',
};

export const ESTIMATE_DISCLAIMER = 'Not billed by the provider; may be inaccurate.';

/** "2026-12-12T10:00:00Z" or "2026-12-12 10:00:00" -> "2026-12-12". */
export function shortDate(value: string | null | undefined): string | null {
  if (!value) return null;
  const m = /^(\d{4}-\d{2}-\d{2})/.exec(String(value));
  return m ? m[1] : null;
}

export function discountNote(discount: DiscountInfo | null | undefined): string | null {
  if (!discount?.applied) return null;
  const rule = (discount.rule_ref ?? '').split('/')[0].trim() || 'negotiated';
  const pct = typeof discount.percent === 'number' ? ` (${Number(discount.percent.toFixed(2))}%)` : '';
  return `Includes ${rule} discount${pct}.`;
}

export function costSourceNote(input: CostSourceInput): SourceNote {
  const discountText = discountNote(input.discount);
  const make = (kind: SourceNoteKind, label: string, text: string): SourceNote => ({
    kind,
    label,
    text,
    discountText,
  });
  const source = input.source ?? null;

  // Only say "billed" when the run's snapshot says the provider reported the amount.
  const billed =
    input.hasSnapshot !== false &&
    (input.hasSnapshot === true || input.level === 'provider_reported' || input.priceList === 'Provider reported');
  if (source === 'provider_reported' && billed) {
    return make('provider_reported', 'Billed', `Billed amount reported by ${input.provider || 'the provider'}.`);
  }
  if (!source || input.hasSnapshot === false || source === 'provider_reported') {
    return make('missing', 'Estimated', 'Estimated. Price source not recorded for older runs.');
  }
  if (source === 'mixed') {
    return make(
      'mixed',
      'Mixed',
      `Estimated from multiple price lists. Not billed by the provider; may be inaccurate.`,
    );
  }
  if (source === 'local_no_pricing') return make('local', 'Local', 'Self-hosted model. No charge.');
  if (source === 'unknown') {
    return make('unpriced', 'Unpriced', 'No price found for this model, so this cost is not counted.');
  }
  if (source === 'custom') {
    const date = shortDate(input.pricedAt);
    return make(
      'custom',
      'Custom price',
      `Estimated from your custom price${date ? ` (updated ${date})` : ''}. Not billed by the provider.`,
    );
  }
  const list = input.priceList || LIST_LABELS[source] || source;
  const date = shortDate(input.priceListSyncedAt);
  const bundled = /^litellm==/.test(input.pricingVersion ?? '') ? 'bundled prices' : null;
  const when = date ? `synced ${date}` : bundled;
  return make('estimated', 'Estimated', `Estimated from ${list}${when ? ` (${when})` : ''}. ${ESTIMATE_DISCLAIMER}`);
}

/** The shape an analytics `cost_source` summary may take: a list of kinds or counts per kind. */
export type AggregateSources = ReadonlyArray<string | null | undefined> | Record<string, number> | null | undefined;

function kindsOf(sources: AggregateSources): string[] {
  if (!sources) return [];
  const raw = Array.isArray(sources) ? sources : Object.keys(sources).filter((k) => (sources as Record<string, number>)[k] > 0);
  return Array.from(new Set((raw as Array<string | null | undefined>).filter((s): s is string => !!s)));
}

/**
 * Note for a total built from many runs. With no source summary it says the figure is an estimate; with a
 * summary it names a single kind, or says the total mixes several.
 */
export function aggregateSourceNote(sources?: AggregateSources, discounted = false): SourceNote {
  const kinds = kindsOf(sources).filter((k) => k !== 'local_no_pricing' && k !== 'unknown');
  const discountText = discounted ? 'Includes negotiated discounts.' : null;
  const make = (kind: SourceNoteKind, label: string, text: string): SourceNote => ({ kind, label, text, discountText });
  if (kinds.length === 1 && kinds[0] === 'provider_reported') {
    return make('provider_reported', 'Billed', 'Billed amounts reported by the provider.');
  }
  if (kinds.length === 1 && kinds[0] === 'custom') {
    return make('custom', 'Custom price', `Estimated from your custom prices. Not billed by the provider.`);
  }
  if (kinds.length === 1) {
    return make('estimated', 'Estimated', `Estimated from ${LIST_LABELS[kinds[0]] ?? kinds[0]}. ${ESTIMATE_DISCLAIMER}`);
  }
  if (kinds.length > 1) {
    return make(
      'mixed',
      'Mixed',
      'Estimated from multiple price lists. Not billed by the provider; may be inaccurate.',
    );
  }
  return make('estimated', 'Estimated', `Estimated from price lists. ${ESTIMATE_DISCLAIMER}`);
}

/** Gauge tooltip text: the metric's own info followed by the aggregate source note. */
export function withAggregateNote(info: string, sources?: AggregateSources): string {
  const note = aggregateSourceNote(sources);
  return `${info}. ${note.text}`;
}
