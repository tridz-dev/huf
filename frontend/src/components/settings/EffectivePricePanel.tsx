import { useCallback, useEffect, useState } from 'react';
import { Loader2, RefreshCw, TriangleAlert } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { getEffectivePricing, syncPricesNow } from '@/services/providerApi';
import type { EffectivePricing, EffectivePricingRates } from '@/types/agent.types';
import { useTimeAgo } from '@/utils/time';
import { CostSourceNote } from '@/components/cost/CostSourceNote';
import { ModelDiscrepancyBadge } from '@/components/priceChecks/ModelDiscrepancyBadge';
import { costSourceNote, discountNote } from '@/lib/cost/costSourceNote';
import { priceSourceLine, resolvedListLabel } from '@/lib/cost/priceSourceCopy';

function sourceBadge(pricing: EffectivePricing) {
  const version = pricing.litellm_version ? ` v${String(pricing.litellm_version).replace(/^v/, '')}` : '';
  switch (pricing.source) {
    case 'custom':
      return { label: 'Your override', variant: 'pill-info' as const };
    case 'genai_prices':
      return { label: 'genai-prices list', variant: 'pill-neutral' as const };
    case 'models_dev':
      return { label: 'models.dev list', variant: 'pill-neutral' as const };
    case 'litellm':
      return { label: `LiteLLM bundled${version}`, variant: 'pill-neutral' as const };
    case 'local_no_pricing':
      return { label: 'Local — free', variant: 'pill-success' as const };
    default:
      return { label: 'No price — runs will show as Unpriced', variant: 'pill-warning' as const };
  }
}

function fmt(rate: number | null | undefined, fallbackLabel = 'Not set'): string {
  return rate == null ? fallbackLabel : `$${rate}`;
}

function formatTokens(n: number): string {
  const short = (v: number, unit: string) => `${Number.isInteger(v) ? v : Number(v.toFixed(1))}${unit}`;
  if (n >= 1_000_000) return short(n / 1_000_000, 'M');
  if (n >= 1000) return short(n / 1000, 'k');
  return String(n);
}

function tierNote(pricing: EffectivePricing): string | undefined {
  if (!pricing.genai_tiered) return undefined;
  const threshold = pricing.genai_tier_threshold;
  const source = pricing.price_source;
  if (source === 'genai-prices') {
    if (threshold == null) {
      return "Tiered pricing: the tier start isn't known for this model, so the base rate is used.";
    }
    return `Tiered pricing: calls above ${formatTokens(threshold)} input tokens use the higher tier rate.`;
  }
  if (!source || source === 'Automatic') {
    const limit = threshold != null ? `${formatTokens(threshold)} input tokens` : 'a size threshold';
    return `Tiered pricing: above ${limit}, Automatic bills these calls from LiteLLM's list (genai-prices tier rates if LiteLLM has no price).`;
  }
  return undefined;
}

function RatesGrid({ rates, muted }: { rates: EffectivePricingRates; muted?: boolean }) {
  const cells: Array<[string, string]> = [
    ['Input', fmt(rates.input)],
    ['Output', fmt(rates.output)],
    ['Cache read', fmt(rates.cache_read, 'Input rate')],
    ['Cache write', fmt(rates.cache_write, 'Input rate')],
  ];
  return (
    <dl className={`grid grid-cols-2 gap-x-3 gap-y-1.5 sm:grid-cols-4 font-mono text-micro ${muted ? 'text-steel-soft' : 'text-ink'}`}>
      {cells.map(([label, value]) => (
        <div key={label}>
          <dt className="whitespace-nowrap text-eyebrow uppercase text-steel-soft">{label}</dt>
          <dd className="whitespace-nowrap tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function SourceCard({
  title,
  active,
  rates,
  emptyText,
  note,
}: {
  title: string;
  active: boolean;
  rates: EffectivePricingRates | null | undefined;
  emptyText: string;
  note?: string;
}) {
  return (
    <div
      className={`min-w-0 space-y-1.5 rounded-md border p-2.5 ${active ? 'border-ink bg-paper' : 'border-line bg-transparent'}`}
      aria-current={active ? 'true' : undefined}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-ink">{title}</span>
        {active && <Badge variant="pill-info">In use</Badge>}
      </div>
      {rates ? <RatesGrid rates={rates} muted={!active} /> : <p className="text-xs text-steel-soft">{emptyText}</p>}
      {rates && note && <p className="text-meta text-steel-soft">{note}</p>}
    </div>
  );
}

/** Shows the price that will actually be applied to runs of a saved AI Model. */
export function EffectivePricePanel({ modelName }: { modelName: string }) {
  const [pricing, setPricing] = useState<EffectivePricing | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const load = useCallback(
    async (isCancelled: () => boolean = () => false) => {
      setFailed(false);
      try {
        const result = await getEffectivePricing(modelName);
        if (!isCancelled()) setPricing(result ?? null);
      } catch {
        if (!isCancelled()) setFailed(true);
      } finally {
        if (!isCancelled()) setLoading(false);
      }
    },
    [modelName],
  );

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void load(() => cancelled);
    return () => {
      cancelled = true;
    };
  }, [load]);

  const handleSync = async () => {
    setSyncing(true);
    try {
      const result = await syncPricesNow();
      if (result?.combined_ok ?? result?.ok) {
        toast.success(`Price lists updated (${result.model_count ?? 0} genai-prices models)`);
      } else {
        const failed = [
          result?.ok === false ? `genai-prices: ${result.status}` : '',
          result?.modelsdev?.ok === false ? `models.dev: ${result.modelsdev.status}` : '',
        ].filter(Boolean);
        toast.error(failed.join(' · ') || "Couldn't update the price lists");
      }
      await load();
    } catch {
      toast.error("Couldn't update the price list");
    } finally {
      setSyncing(false);
    }
  };

  const badge = pricing ? sourceBadge(pricing) : null;
  const synced = pricing?.genai_synced_at;
  const syncedAgo = useTimeAgo(synced);
  const modelsdevSynced = pricing?.modelsdev_synced_at;
  const modelsdevSyncedAgo = useTimeAgo(modelsdevSynced);

  return (
    <div className="space-y-3 rounded-md border border-line bg-paper-deep/40 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink">Effective price</span>
        <span className="flex flex-wrap items-center gap-1.5">
          <ModelDiscrepancyBadge modelName={modelName} />
          {badge && <Badge variant={badge.variant}>{badge.label}</Badge>}
        </span>
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-xs text-steel-soft">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Checking price…
        </div>
      )}
      {!loading && failed && <p className="text-xs text-steel-soft">Couldn&apos;t load the effective price.</p>}

      {!loading && pricing && (
        <>
          {pricing.price_source_level && (
            <p className="text-xs text-steel-soft" data-testid="price-source-level">
              {priceSourceLine({
                level: pricing.price_source_level,
                setting: pricing.effective_price_source ?? pricing.price_source,
                provider: pricing.price_source_provider,
                resolved: resolvedListLabel(pricing.source),
              })}
            </p>
          )}
          {pricing.resolution_path && <p className="text-xs text-steel-soft">Price chosen: {pricing.resolution_path}</p>}
          {pricing.discount_rule && (
            <p className="text-xs text-steel-soft">
              {discountNote({
                applied: true,
                percent: pricing.discount_rule.percent,
                rule_ref: pricing.discount_rule.rule_ref,
              })}{' '}
              Applies to new runs.
            </p>
          )}
          <CostSourceNote
            note={costSourceNote({
              source: pricing.source,
              pricingVersion: pricing.pricing_version,
              priceListSyncedAt: pricing.synced_at,
            })}
          />
          {pricing.source === 'none' && (
            <p className="text-xs text-steel-soft">
              No price is known for this model, so its cost is not counted. Choose Custom prices below to set one.
            </p>
          )}
          {pricing.source === 'local_no_pricing' && (
            <p className="text-xs text-steel-soft">Self-hosted model — runs are free.</p>
          )}
          <p className="text-eyebrow uppercase text-steel-soft">USD per 1M tokens</p>
          <div className="grid grid-cols-1 gap-2">
            <SourceCard
              title="genai-prices list"
              active={pricing.source === 'genai_prices'}
              rates={pricing.genai_rates}
              emptyText="This list has no price for the model"
              note={tierNote(pricing)}
            />
            <SourceCard
              title="LiteLLM bundled list"
              active={pricing.source === 'litellm'}
              rates={pricing.litellm_rates}
              emptyText="This list has no price for the model"
            />
            <SourceCard
              title="models.dev list"
              active={pricing.source === 'models_dev'}
              rates={pricing.modelsdev_rates}
              emptyText="This list has no price for the model"
            />
            {pricing.custom_rates && (
              <SourceCard title="Your custom prices" active={pricing.source === 'custom'} rates={pricing.custom_rates} emptyText="" />
            )}
          </div>
          <p className="text-xs text-steel-soft">
            genai-prices and models.dev are community-maintained lists. Prices for brand-new models can lag or be
            missing; use Custom prices for negotiated rates or if a price looks wrong.
          </p>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-steel-soft">
              Last synced: genai-prices {synced ? syncedAgo : 'never'} · models.dev {modelsdevSynced ? modelsdevSyncedAgo : 'never'}
            </span>
            <Button type="button" variant="outline" size="sm" onClick={handleSync} disabled={syncing}>
              {syncing ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="mr-1.5 h-3.5 w-3.5" />}
              Sync now
            </Button>
          </div>
          {pricing.genai_stale && (
            <p className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-400">
              <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              {synced
                ? "The genai-prices list hasn't been refreshed in over 14 days, so Automatic is using the LiteLLM list."
                : "The genai-prices list hasn't been synced yet, so Automatic is using the LiteLLM list."}
            </p>
          )}
          {pricing.modelsdev_stale && (
            <p className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-400">
              <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              {modelsdevSynced
                ? "The models.dev list hasn't been refreshed in over 14 days, so Automatic isn't using it."
                : "The models.dev list hasn't been synced yet, so Automatic isn't using it."}
            </p>
          )}
        </>
      )}

      <p className="text-xs text-steel-soft">
        How cost is calculated: the amount billed by the provider is used first, then the price source chosen below.
        Automatic uses the genai-prices list when it knows the model and is fresh, otherwise LiteLLM&apos;s bundled
        list, then the models.dev list if neither knows the model. If none apply, the run shows as Unpriced.
      </p>
    </div>
  );
}
