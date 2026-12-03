import { useEffect, useMemo, useState } from 'react';
import { getEmbeddingOptions, type EmbeddingOptions } from '@/services/knowledge/embeddingApi';
import { friendlyModelName } from '@/lib/display/modelName';
import { looksLikeEmbeddingModel } from './createSourceHelpers';

export interface EmbeddingOption {
  value: string;
  label: string;
  provider: string;
}

/** `Google embeddings` already names its provider; other names get it as a prefix. */
export function optionLabel(provider: string, friendly: string): string {
  return friendly.toLowerCase().includes(provider.toLowerCase()) ? friendly : `${provider} · ${friendly}`;
}

/** Embedding models of the providers set up on this site. ``ready`` flips once the lookup finished. */
export function useEmbeddingModels(enabled: boolean) {
  const [data, setData] = useState<EmbeddingOptions>({ providers: [], models: [] });
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!enabled || ready) return;
    let alive = true;
    getEmbeddingOptions()
      .catch(() => ({ providers: [], models: [] }) as EmbeddingOptions)
      .then((d) => {
        if (!alive) return;
        setData(d);
        setReady(true);
      });
    return () => {
      alive = false;
    };
  }, [enabled, ready]);

  const options = useMemo<EmbeddingOption[]>(() => {
    const label = (name: string) => data.providers.find((p) => p.name === name)?.label || name;
    const embed = data.models.filter((m) => looksLikeEmbeddingModel(m.model_name));
    return (embed.length > 0 ? embed : data.models).map((m) => ({
      value: m.model_id || m.model_name,
      label: optionLabel(label(m.provider), friendlyModelName(m.model_id || m.model_name)),
      provider: m.provider,
    }));
  }, [data]);

  return { options, ready, hasProvider: data.providers.length > 0 && options.length > 0 };
}
