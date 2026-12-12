import { useEffect, useState } from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { EffectivePricePanel } from '@/components/settings/EffectivePricePanel';
import { getEffectivePricing } from '@/services/providerApi';
import { getPriceSourceContext, type PriceSourceContext } from '@/services/billing/priceSourceApi';
import { MODEL_INHERIT, modelSourceNote } from '@/lib/cost/priceSourceCopy';
import { useTimeAgo } from '@/utils/time';
import type { PriceSource } from '@/types/agent.types';

export interface PricingFormValues {
  price_source: PriceSource;
  input_cost_per_1m_tokens: string;
  output_cost_per_1m_tokens: string;
  cached_input_cost_per_1m_tokens: string;
  cached_input_write_cost_per_1m_tokens: string;
}

type RateField = Exclude<keyof PricingFormValues, 'price_source'>;

const RATE_FIELDS: Array<{ field: RateField; id: string; label: string; hint: string; placeholder: string }> = [
  {
    field: 'input_cost_per_1m_tokens',
    id: 'input_cost',
    label: 'Input cost per 1M tokens (USD)',
    hint: 'Cost in USD per 1 million prompt/input tokens. E.g. enter 2.50 for $2.50 per 1M tokens. Enter 0 for free/self-hosted models.',
    placeholder: 'e.g. 2.50',
  },
  {
    field: 'output_cost_per_1m_tokens',
    id: 'output_cost',
    label: 'Output cost per 1M tokens (USD)',
    hint: 'Cost in USD per 1 million completion/output tokens. E.g. enter 10.00 for $10.00 per 1M tokens.',
    placeholder: 'e.g. 10.00',
  },
  {
    field: 'cached_input_cost_per_1m_tokens',
    id: 'cached_input_cost',
    label: 'Cache read cost per 1M tokens (USD)',
    hint: 'Price for prompt cache hits. Leave blank to bill cached tokens at the input rate.',
    placeholder: 'Blank = input rate',
  },
  {
    field: 'cached_input_write_cost_per_1m_tokens',
    id: 'cached_input_write_cost',
    label: 'Cache write cost per 1M tokens (USD)',
    hint: 'Price for tokens written to the prompt cache (for example Anthropic cache creation). Leave blank to bill them at the input rate.',
    placeholder: 'Blank = input rate',
  },
];

interface ModelPricingSectionProps {
  values: PricingFormValues;
  onChange: (patch: Partial<PricingFormValues>) => void;
  /** Name of the saved AI Model being edited; omitted when creating a new one. */
  editedModelName?: string;
  /** Selected provider, used to explain what "Use provider default" resolves to. */
  provider?: string;
}

/** Price source picker, effective-price panel and custom rate inputs of the model form. */
export function ModelPricingSection({ values, onChange, editedModelName, provider }: ModelPricingSectionProps) {
  const [providerContext, setProviderContext] = useState<PriceSourceContext | null>(null);
  const [litellmVersion, setLitellmVersion] = useState<string | null>(null);
  const [genaiSyncedAt, setGenaiSyncedAt] = useState<string | null>(null);
  const [modelsdevSyncedAt, setModelsdevSyncedAt] = useState<string | null>(null);
  const genaiSyncedAgo = useTimeAgo(genaiSyncedAt);
  const modelsdevSyncedAgo = useTimeAgo(modelsdevSyncedAt);

  useEffect(() => {
    const clear = () => {
      setLitellmVersion(null);
      setGenaiSyncedAt(null);
      setModelsdevSyncedAt(null);
    };
    if (!editedModelName) {
      clear();
      return;
    }
    let cancelled = false;
    getEffectivePricing(editedModelName)
      .then((result) => {
        if (!cancelled) {
          setLitellmVersion(result?.litellm_version ? String(result.litellm_version).replace(/^v/, '') : null);
          setGenaiSyncedAt(result?.genai_synced_at ?? null);
          setModelsdevSyncedAt(result?.modelsdev_synced_at ?? null);
        }
      })
      .catch(() => {
        if (!cancelled) clear();
      });
    return () => {
      cancelled = true;
    };
  }, [editedModelName]);

  useEffect(() => {
    if (!provider) {
      setProviderContext(null);
      return;
    }
    let cancelled = false;
    getPriceSourceContext(provider)
      .then((result) => !cancelled && setProviderContext(result ?? null))
      .catch(() => !cancelled && setProviderContext(null));
    return () => {
      cancelled = true;
    };
  }, [provider]);

  const priceSourceOptions: Array<{ value: PriceSource; id: string; label: string; description: string }> = [
    {
      value: MODEL_INHERIT,
      id: 'inherit',
      label: 'Use provider default',
      description: "Follow the provider's price source, or the global default when the provider has none.",
    },
    {
      value: 'Automatic',
      id: 'automatic',
      label: 'Automatic',
      description:
        "genai-prices list when available and fresh, otherwise LiteLLM's bundled list, then the models.dev list if neither knows the model",
    },
    {
      value: 'genai-prices',
      id: 'genai',
      label: 'genai-prices list',
      description: `Curated community price list, synced daily${
        genaiSyncedAt ? ` · last synced ${genaiSyncedAgo}` : ''
      }`,
    },
    {
      value: 'models.dev',
      id: 'modelsdev',
      label: 'models.dev list',
      description: `Community model catalogue used by opencode, synced daily${
        modelsdevSyncedAt ? ` · last synced ${modelsdevSyncedAgo}` : ''
      }`,
    },
    {
      value: 'LiteLLM',
      id: 'litellm',
      label: 'LiteLLM bundled list',
      description: `Prices shipped with LiteLLM${litellmVersion ? ` v${litellmVersion}` : ''}`,
    },
    {
      value: 'Custom',
      id: 'custom',
      label: 'Custom prices',
      description:
        "Use the prices below (USD per 1M tokens), e.g. for negotiated rates or models the lists don't know. An amount billed by the provider still takes priority.",
    },
  ];

  return (
    <div className="border-t pt-4 space-y-4">
      {editedModelName && <EffectivePricePanel modelName={editedModelName} />}
      <div className="space-y-2">
        <Label id="price_source_label">Price source</Label>
        <RadioGroup
          aria-labelledby="price_source_label"
          value={values.price_source}
          onValueChange={(value) => onChange({ price_source: value as PriceSource })}
        >
          {priceSourceOptions.map((option) => (
            <div key={option.value} className="flex items-start gap-3">
              <RadioGroupItem value={option.value} id={`price_source_${option.id}`} className="mt-0.5" />
              <div className="space-y-0.5">
                <Label htmlFor={`price_source_${option.id}`}>{option.label}</Label>
                <p className="text-xs text-steel-soft">{option.description}</p>
                {values.price_source === option.value && (
                  <p className="text-meta text-ink" data-testid="price-source-note">
                    {modelSourceNote({
                      setting: option.value,
                      provider,
                      providerSetting: providerContext?.setting,
                      globalDefault: providerContext?.global_default,
                    })}
                  </p>
                )}
              </div>
            </div>
          ))}
        </RadioGroup>
      </div>

      {values.price_source === 'Custom' && (
        <div className="space-y-3">
          {RATE_FIELDS.map(({ field, id, label, hint, placeholder }) => (
            <div key={field} className="space-y-2">
              <Label htmlFor={id}>{label}</Label>
              <p className="text-xs text-steel-soft">{hint}</p>
              <Input
                id={id}
                type="number"
                min="0"
                step="0.00000001"
                placeholder={placeholder}
                value={values[field]}
                onChange={(e) => onChange({ [field]: e.target.value })}
              />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
