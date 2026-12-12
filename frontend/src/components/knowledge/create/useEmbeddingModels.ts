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

/** Drops repeated ids, then tells apart labels that still collide by adding a short suffix from the model id. */
export function distinguishOptions(options: EmbeddingOption[]): EmbeddingOption[] {
  const seen = new Set<string>();
  const unique = options.filter((o) => (seen.has(o.value) ? false : (seen.add(o.value), true)));
  const count = new Map<string, number>();
  unique.forEach((o) => count.set(o.label, (count.get(o.label) ?? 0) + 1));
  return unique.map((o) => {
    if ((count.get(o.label) ?? 0) < 2) return o;
    const bare = (o.value.split('/').pop() ?? o.value).toLowerCase();
    const tokens = bare.split(/[-_:]+/).filter(Boolean);
    const at = Math.max(tokens.lastIndexOf('embedding'), tokens.lastIndexOf('embed'));
    const suffix = tokens.slice(at + 1).join(' ') || tokens.join(' ');
    return { ...o, label: `${o.label} (${suffix})` };
  });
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
    return distinguishOptions((embed.length > 0 ? embed : data.models).map((m) => ({
      value: m.model_id || m.model_name,
      label: optionLabel(label(m.provider), friendlyModelName(m.model_id || m.model_name)),
      provider: m.provider,
    })));
  }, [data]);

  return { options, ready, hasProvider: data.providers.length > 0 && options.length > 0 };
}
