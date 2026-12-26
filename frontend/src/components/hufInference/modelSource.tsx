import { useEffect, useMemo, useState } from 'react';
import { Wallet } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import type { ComboboxOption } from '@/components/ui/combobox';
import { isChatModel } from '@/lib/chatModel';
import { getProviderStatus } from '@/services/hubApi';
import { ProviderLogo, brandForModel } from './ProviderLogos';
import { WALLET_COPY, bareModelId, fmt, formatUsd, modelHint, modelsCount } from './walletCopy';

/** Record name of the wallet's provider. UI copy says "HUF Wallet" (WALLET_COPY.brand). */
export const HUF_INFERENCE = 'HUF Inference';

interface ProviderLike {
  name: string;
  provider_name?: string;
}
interface ModelLike {
  name: string;
  model_name?: string;
  provider: string;
  modalities?: string;
}

const WALLET_PREFIX = 'wallet:';
const KEY_PREFIX = 'provider:';

/** Internal fixtures such as `_TestProvider` are never shown to users. */
export const isHiddenProvider = (p: ProviderLike): boolean => (p.provider_name || p.name).startsWith('_');

/** Which providers hold a stored key or a local endpoint (null while unknown). */
export function useConfiguredProviders(): Record<string, boolean> | null {
  const [configured, setConfigured] = useState<Record<string, boolean> | null>(null);
  useEffect(() => {
    let live = true;
    Promise.resolve()
      .then(() => getProviderStatus())
      .then((rows) => {
        if (live && Array.isArray(rows)) setConfigured(Object.fromEntries(rows.map((r) => [r.name, r.configured])));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  return configured;
}

interface Args {
  providers: ProviderLike[];
  models: ModelLike[];
  configured: Record<string, boolean> | null;
  provider: string;
  model: string;
  balanceUsd: number | null;
  onAddModel?: () => void;
}

/**
 * Options for the "Model source" and "Model" fields (mockup 05): one wallet group that lists its models,
 * then one row per provider that holds its own key. Provider rows carry the same model count as the
 * own-keys page (every model of the provider, not only chat ones).
 */
export function useModelSource({ providers, models, configured, provider, model, balanceUsd, onAddModel }: Args) {
  return useMemo(() => {
    const usable = (p: ProviderLike) =>
      p.name === provider || (!isHiddenProvider(p) && (configured === null || configured[p.name] === true));
    const wallet = providers.find((p) => p.name === HUF_INFERENCE && usable(p));
    const byok = providers.filter((p) => p.name !== HUF_INFERENCE && usable(p));
    const walletModels = models.filter((m) => m.provider === HUF_INFERENCE && isChatModel(m as never));

    const walletMeta = (
      <>
        <Badge variant="pill-info">{WALLET_COPY.picker_default}</Badge>
        {balanceUsd != null ? (
          <span className="text-muted-foreground">{fmt('picker_left', { balance: formatUsd(balanceUsd) })}</span>
        ) : null}
      </>
    );
    const walletIcon = <Wallet className="h-4 w-4 text-signal" aria-hidden />;

    const sourceOptions: ComboboxOption[] = [];
    if (wallet) {
      walletModels.forEach((m, i) => {
        const brand = brandForModel(m.name);
        sourceOptions.push({
          value: `${WALLET_PREFIX}${m.name}`,
          label: bareModelId(m.name),
          icon: brand ? <ProviderLogo brand={brand} size={16} decorative /> : undefined,
          triggerLabel: WALLET_COPY.brand,
          triggerIcon: walletIcon,
          meta: modelHint(m.name),
          group: WALLET_COPY.picker_group_wallet,
          groupMeta: i === 0 ? walletMeta : undefined,
        });
      });
    }
    for (const p of byok) {
      sourceOptions.push({
        value: `${KEY_PREFIX}${p.name}`,
        label: p.provider_name || p.name,
        group: WALLET_COPY.picker_group_byok,
        meta: modelsCount(models.filter((m) => m.provider === p.name).length),
      });
    }

    const sourceValue =
      provider === HUF_INFERENCE ? (model ? `${WALLET_PREFIX}${model}` : '') : provider ? `${KEY_PREFIX}${provider}` : '';

    /** Returns the provider/model a picked source option stands for, or null for an empty pick. */
    const resolveSource = (value: string): { provider: string; model: string } | null => {
      if (value.startsWith(WALLET_PREFIX)) return { provider: HUF_INFERENCE, model: value.slice(WALLET_PREFIX.length) };
      if (value.startsWith(KEY_PREFIX)) return { provider: value.slice(KEY_PREFIX.length), model: '' };
      return null;
    };

    const providerModels = models.filter((m) => m.provider === provider && isChatModel(m as never));
    const modelOptions: ComboboxOption[] = [
      ...providerModels.map((m) => {
        const brand = brandForModel(m.name);
        return {
          value: m.name,
          label: bareModelId(m.model_name || m.name),
          icon: brand ? <ProviderLogo brand={brand} size={16} decorative /> : undefined,
          meta: modelHint(m.name),
        };
      }),
      ...(onAddModel && provider ? [{ value: '__add_model__', label: '+ Add model', action: onAddModel }] : []),
    ];

    return { sourceOptions, sourceValue, resolveSource, modelOptions };
  }, [providers, models, configured, provider, model, balanceUsd, onAddModel]);
}
