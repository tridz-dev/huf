import { useEffect, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getPriceSourceContext, type PriceSourceContext } from '@/services/billing/priceSourceApi';
import { GLOBAL_CHOICES, PROVIDER_INHERIT, providerCountsText, providerSourceView } from '@/lib/cost/priceSourceCopy';
import type { ProviderPriceSource } from '@/types/agent.types';

interface ProviderPriceSourceCardProps {
  value: ProviderPriceSource;
  onChange: (value: ProviderPriceSource) => void;
  /** Saved provider name; counts are only shown for a saved provider. */
  providerName?: string;
}

/** Price source of an AI Provider: follows the global default or overrides it. */
export function ProviderPriceSourceCard({ value, onChange, providerName }: ProviderPriceSourceCardProps) {
  const [context, setContext] = useState<PriceSourceContext | null>(null);

  useEffect(() => {
    if (!providerName) {
      setContext(null);
      return;
    }
    let cancelled = false;
    getPriceSourceContext(providerName)
      .then((result) => !cancelled && setContext(result ?? null))
      .catch(() => !cancelled && setContext(null));
    return () => {
      cancelled = true;
    };
  }, [providerName]);

  const view = providerSourceView(value, context?.global_default ?? 'Automatic');

  return (
    <div className="space-y-2 rounded-md border p-3" data-testid="provider-price-source">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="provider_price_source">Price source</Label>
        <Badge variant={view.variant}>{view.badge}</Badge>
      </div>
      <p className="text-meta text-steel">{view.text}</p>
      <div className="flex items-center gap-2">
        <Select value={view.isOverride ? value : ''} onValueChange={(v) => onChange(v as ProviderPriceSource)}>
          <SelectTrigger id="provider_price_source" aria-label="Override price source">
            <SelectValue placeholder="Override the global default" />
          </SelectTrigger>
          <SelectContent>
            {GLOBAL_CHOICES.map((choice) => (
              <SelectItem key={choice} value={choice}>
                {choice}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {view.isOverride && (
          <Button type="button" variant="outline" size="sm" onClick={() => onChange(PROVIDER_INHERIT)}>
            Use global default
          </Button>
        )}
      </div>
      {context && (
        <p className="text-meta text-steel-soft" data-testid="provider-price-counts">
          {providerCountsText(context.inherit, context.override, context.custom)}
        </p>
      )}
    </div>
  );
}
