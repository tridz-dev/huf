import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { getEffectivePricing } from '@/services/providerApi';
import type { EffectivePricing, EffectivePricingRates } from '@/types/agent.types';

function sourceBadge(pricing: EffectivePricing) {
  const version = pricing.litellm_version ? ` v${String(pricing.litellm_version).replace(/^v/, '')}` : '';
  switch (pricing.source) {
    case 'custom':
      return { label: 'Your override', variant: 'pill-info' as const };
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

function RatesGrid({ rates, muted }: { rates: EffectivePricingRates; muted?: boolean }) {
  const cells: Array<[string, string]> = [
    ['Input', fmt(rates.input)],
    ['Output', fmt(rates.output)],
    ['Cache read', fmt(rates.cache_read, 'Input rate')],
    ['Cache write', fmt(rates.cache_write, 'Input rate')],
  ];
  return (
    <dl className={`grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-[12px] sm:grid-cols-4 ${muted ? 'text-steel-soft' : 'text-ink'}`}>
      {cells.map(([label, value]) => (
        <div key={label}>
          <dt className="text-[10.5px] uppercase tracking-wide text-steel-soft">{label}</dt>
          <dd className="tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Shows the price that will actually be applied to runs of a saved AI Model. */
export function EffectivePricePanel({ modelName }: { modelName: string }) {
  const [pricing, setPricing] = useState<EffectivePricing | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailed(false);
    getEffectivePricing(modelName)
      .then((result) => {
        if (!cancelled) setPricing(result ?? null);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [modelName]);

  const badge = pricing ? sourceBadge(pricing) : null;

  return (
    <div className="space-y-3 rounded-md border border-line bg-paper-deep/40 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink">Effective price</span>
        {badge && <Badge variant={badge.variant}>{badge.label}</Badge>}
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-xs text-steel-soft">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Checking price…
        </div>
      )}
      {!loading && failed && <p className="text-xs text-steel-soft">Couldn&apos;t load the effective price.</p>}

      {!loading && pricing && (
        <>
          {pricing.source === 'none' ? (
            <p className="text-xs text-steel-soft">
              No price is known for this model, so its cost is not counted. Turn on custom pricing below to set one.
            </p>
          ) : pricing.source === 'local_no_pricing' ? (
            <p className="text-xs text-steel-soft">Self-hosted model — runs are free.</p>
          ) : (
            <>
              <p className="text-[10.5px] uppercase tracking-wide text-steel-soft">USD per 1M tokens</p>
              <RatesGrid rates={pricing.rates} />
            </>
          )}
          {pricing.custom_overrides_litellm && pricing.litellm_rates && (
            <div className="space-y-1">
              <p className="text-[11px] text-steel-soft">LiteLLM price list (not used, for comparison)</p>
              <RatesGrid rates={pricing.litellm_rates} muted />
            </div>
          )}
        </>
      )}

      <p className="text-xs text-steel-soft">
        How cost is calculated: the amount billed by the provider is used first, then your override on this model,
        then LiteLLM&apos;s bundled price list. If none apply, the run shows as Unpriced.
      </p>
    </div>
  );
}
