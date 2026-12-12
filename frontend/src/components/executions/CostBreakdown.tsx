import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { formatUsd, getCostSourceInfo } from '@/lib/cost/costLabels';
import { costSourceNote } from '@/lib/cost/costSourceNote';
import { priceSourceLine } from '@/lib/cost/priceSourceCopy';
import { CostSourceNote } from '@/components/cost/CostSourceNote';
import { DiscountSteps, type DiscountSnapshot } from '@/components/executions/DiscountSteps';
import { linkRoutes } from '@/lib/link-routes';
import { cn } from '@/lib/utils';
import { parseServerDate } from '@/lib/serverTime';

export interface PricingSnapshot {
  schema_version?: number;
  source?: string;
  status?: string;
  rates?: {
    input?: number | null;
    output?: number | null;
    cache_read?: number | null;
    cache_write?: number | null;
  } | null;
  tokens?: {
    input?: number | null;
    cached?: number | null;
    cache_creation?: number | null;
    output?: number | null;
  } | null;
  pricing_version?: string | null;
  priced_at?: string | null;
  price_list?: string | null;
  price_list_synced_at?: string | null;
  /** How the price was chosen, e.g. "Automatic -> genai-prices (fresh)". Absent on older runs. */
  resolution_path?: string | null;
  /** model | provider | global | provider_reported. Absent on runs priced before the hierarchy (schema 1). */
  price_source_level?: string | null;
  price_source_setting?: string | null;
  price_source_provider?: string | null;
  price_source_resolved?: string | null;
  list_cost?: number | null;
  discount?: DiscountSnapshot | null;
  rounds?: Array<{ source?: string; cost?: number | null }>;
}

export function parsePricingSnapshot(raw: unknown): PricingSnapshot | null {
  if (!raw) return null;
  if (typeof raw === 'object') return raw as PricingSnapshot;
  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? (parsed as PricingSnapshot) : null;
    } catch {
      return null;
    }
  }
  return null;
}

/** "litellm==1.83.0" -> "LiteLLM v1.83.0 bundled prices"; internal tags otherwise hidden. */
function formatPriceList(version: string | null | undefined): string | null {
  if (!version) return null;
  const m = /^litellm==(.+)$/.exec(version);
  if (m) return `LiteLLM v${m[1]} bundled prices`;
  if (version === 'custom') return 'your price on the AI Model';
  const g = /^genai-prices@(\d{4}-\d{2}-\d{2})/.exec(version);
  if (g) return `genai-prices list (synced ${g[1]})`;
  const d = /^models\.dev@(\d{4}-\d{2}-\d{2})/.exec(version);
  if (d) return `models.dev list (synced ${d[1]})`;
  return null;
}

function formatPricedAt(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = parseServerDate(iso);
  return d ? d.toLocaleString() : null;
}

function Row({
  label,
  tokens,
  rate,
}: {
  label: string;
  tokens: number | null | undefined;
  rate: number | null | undefined;
}) {
  const t = tokens ?? 0;
  const subtotal = rate != null ? (t * rate) / 1_000_000 : null;
  return (
    <tr className="border-t border-line">
      <td className="py-1.5 pr-1.5 text-steel">{label}</td>
      <td className="py-1.5 pr-1.5 text-right tabular-nums">{t.toLocaleString()}</td>
      <td className="py-1.5 pr-1.5 text-right tabular-nums">{rate != null ? `$${rate}` : '—'}</td>
      <td className="py-1.5 text-right tabular-nums">{subtotal != null ? formatUsd(subtotal) : '—'}</td>
    </tr>
  );
}

export function CostBreakdown({
  snapshot,
  model,
}: {
  snapshot: PricingSnapshot | null;
  model?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const sourceInfo = getCostSourceInfo(snapshot?.source);
  const tokens = snapshot?.tokens ?? {};
  const rates = snapshot?.rates ?? {};
  // Cached reads and cache writes are part of the input count; bill only the rest at the input rate.
  const freshInput = Math.max(0, (tokens.input ?? 0) - (tokens.cached ?? 0) - (tokens.cache_creation ?? 0));
  const parts: Array<[number, number | null | undefined]> = [
    [freshInput, rates.input],
    [tokens.cached ?? 0, rates.cache_read],
    [tokens.cache_creation ?? 0, rates.cache_write],
    [tokens.output ?? 0, rates.output],
  ];
  const ratesComplete = parts.every(([t, r]) => t === 0 || r != null);
  const computedTotal = parts.reduce((sum, [t, r]) => sum + (r != null ? (t * r) / 1_000_000 : 0), 0);
  const priceList = formatPriceList(snapshot?.pricing_version);
  const pricedAt = formatPricedAt(snapshot?.priced_at);
  const syncedAt = formatPricedAt(snapshot?.price_list_synced_at);

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="rounded-md border border-line">
      <CollapsibleTrigger className="flex w-full items-center justify-between px-3 py-2 text-ui-text text-ink">
        How this cost was calculated
        <ChevronDown className={cn('h-4 w-4 text-steel transition-transform', open && 'rotate-180')} />
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-3 border-t border-line px-3 py-3 text-meta">
        {snapshot ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full font-mono text-meta">
                <thead>
                  <tr className="text-steel-soft">
                    <th className="pb-1 pr-1.5 text-left font-normal">Part</th>
                    <th className="pb-1 pr-1.5 text-right font-normal">Tokens</th>
                    <th className="pb-1 pr-1.5 text-right font-normal">Rate /1M</th>
                    <th className="pb-1 text-right font-normal">Subtotal</th>
                  </tr>
                </thead>
                <tbody className="text-ink">
                  <Row label="Input (non-cached)" tokens={freshInput} rate={rates.input} />
                  <Row label="Cache read" tokens={tokens.cached} rate={rates.cache_read} />
                  <Row label="Cache write" tokens={tokens.cache_creation} rate={rates.cache_write} />
                  <Row label="Output" tokens={tokens.output} rate={rates.output} />
                  {ratesComplete && (
                    <tr className="border-t border-line font-medium">
                      <td className="py-1.5 pr-1.5" colSpan={3}>
                        Total
                      </td>
                      <td className="py-1.5 text-right tabular-nums">{formatUsd(computedTotal)}</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <p className="text-steel">
              Source: {sourceInfo.label}
              {priceList ? ` · ${priceList}` : ''}
              {pricedAt ? ` · priced ${pricedAt}` : ''}
            </p>
            {snapshot.price_source_level && (
              <p className="text-steel" data-testid="price-source-line">
                {priceSourceLine({
                  level: snapshot.price_source_level,
                  setting: snapshot.price_source_setting,
                  provider: snapshot.price_source_provider,
                  resolved: snapshot.price_source_resolved,
                })}
                {syncedAt ? ` Price list synced ${syncedAt}.` : ''}
              </p>
            )}
            {!snapshot.price_source_level && snapshot.resolution_path && (
              <p className="text-steel">
                Price chosen: {snapshot.resolution_path}
                {syncedAt ? ` · price list synced ${syncedAt}` : ''}
              </p>
            )}
            {snapshot.discount?.applied && (
              <DiscountSteps
                discount={snapshot.discount}
                listCost={snapshot.list_cost}
                standardCost={ratesComplete ? computedTotal : null}
              />
            )}
            <CostSourceNote
              note={costSourceNote({
                source: snapshot.source,
                priceList: snapshot.price_list,
                priceListSyncedAt: snapshot.price_list_synced_at,
                pricingVersion: snapshot.pricing_version,
                pricedAt: snapshot.priced_at,
                discount: snapshot.discount,
                hasSnapshot: true,
              })}
            />
            {(snapshot.source === 'unknown' || snapshot.status === 'unavailable') && (
              <p className="text-steel">
                {snapshot.source === 'unknown'
                  ? 'No price was found for this model, so this run is left out of cost totals.'
                  : 'Some rounds had no price, so this cost is incomplete.'}{' '}
                Set a custom price on the model to include future runs.
              </p>
            )}
            {snapshot.source === 'provider_reported' && (
              <p className="text-steel">
                The total is the amount the provider billed, so it may differ from the rate-based rows above.
              </p>
            )}
            {snapshot.rounds && snapshot.rounds.length > 1 && (
              <ul className="space-y-0.5 text-steel">
                {snapshot.rounds.map((r, i) => (
                  <li key={i}>
                    Round {i + 1}: {getCostSourceInfo(r.source).label}
                    {typeof r.cost === 'number' ? ` · ${formatUsd(r.cost)}` : ''}
                  </li>
                ))}
              </ul>
            )}
          </>
        ) : (
          <p className="text-steel">
            Rate details weren&apos;t recorded for this run (created before pricing snapshots).{' '}
            {costSourceNote({ hasSnapshot: false }).text}
          </p>
        )}
        {model && (
          <Link to={linkRoutes.aiModel(model)} className="inline-block text-signal-ink hover:underline">
            Override price
          </Link>
        )}
      </CollapsibleContent>
    </Collapsible>
  );
}
