import type { PriceSource, ProviderPriceSource } from '@/types/agent.types';

/** Plain-language copy for the global -> provider -> model price source hierarchy. */

export const PROVIDER_INHERIT: ProviderPriceSource = 'Use global default';
export const MODEL_INHERIT: PriceSource = 'Use provider default';
export const GLOBAL_CHOICES = ['Automatic', 'genai-prices', 'models.dev', 'LiteLLM'] as const;

export interface ProviderSourceView {
  badge: 'Global default' | 'Override';
  variant: 'pill-info' | 'pill-warning';
  text: string;
  isOverride: boolean;
}

export function providerSourceView(setting: string | null | undefined, globalDefault: string): ProviderSourceView {
  const isOverride = !!setting && setting !== PROVIDER_INHERIT;
  if (!isOverride) {
    return {
      badge: 'Global default',
      variant: 'pill-info',
      text: `Uses the global default: ${globalDefault}. Change it in Price settings.`,
      isOverride,
    };
  }
  return {
    badge: 'Override',
    variant: 'pill-warning',
    text: `Overrides the global default (${globalDefault}). Models that inherit use ${setting}.`,
    isOverride,
  };
}

export function providerCountsText(inherit: number, override: number, custom: number): string {
  const noun = (n: number) => (n === 1 ? 'model' : 'models');
  return `${inherit} ${noun(inherit)} inherit this · ${override} override it · ${custom} use custom rates`;
}

export interface ModelNoteInput {
  setting: string | null | undefined;
  provider?: string | null;
  providerSetting?: string | null;
  globalDefault?: string | null;
}

/** The note under the selected model price source option. */
export function modelSourceNote({ setting, provider, providerSetting, globalDefault }: ModelNoteInput): string {
  const name = provider || 'the provider';
  if (setting === 'Custom') return 'Custom rates. Provider and global price sources are ignored.';
  if (!setting || setting === MODEL_INHERIT) {
    if (providerSetting && providerSetting !== PROVIDER_INHERIT) {
      return `Inherits from ${name}: ${providerSetting} (${name} override).`;
    }
    return `Inherits the global default: ${globalDefault || 'Automatic'} (${name} has no override).`;
  }
  return `Override: ${setting}. Ignores ${name} and the global default.`;
}

export interface PriceSourceInfo {
  /** model | provider | global | provider_reported. Absent on runs priced before the hierarchy existed. */
  level?: string | null;
  /** The price source choice, for example "Automatic". */
  setting?: string | null;
  provider?: string | null;
  /** The concrete list used, for example "genai-prices". */
  resolved?: string | null;
}

/** One line saying where the price source of a run (or a model's panel) was chosen. Null for older runs. */
export function priceSourceLine({ level, setting, provider, resolved }: PriceSourceInfo): string | null {
  if (!level) return null;
  if (level === 'provider_reported') return 'Cost reported by provider. Price sources not used.';
  if (setting === 'Custom') return 'Custom rates. Provider and global price sources are ignored.';
  const list = setting || 'Automatic';
  if (level === 'provider') {
    return `Price source: ${list}, set on provider ${provider || 'the provider'} (model inherits).`;
  }
  if (level === 'global') {
    return list === 'Automatic' && resolved
      ? `Price source: Automatic (global default) → ${resolved}.`
      : `Price source: ${list} (global default).`;
  }
  return `Price source: ${list}, set on this model.`;
}

const RESOLVED_LABELS: Record<string, string> = {
  genai_prices: 'genai-prices',
  models_dev: 'models.dev',
  litellm: 'LiteLLM',
};

/** Concrete list name for an EffectivePricing.source value, or null when no list priced it. */
export function resolvedListLabel(source: string | null | undefined): string | null {
  return source ? (RESOLVED_LABELS[source] ?? null) : null;
}

export function confirmGlobalChangeText(modelCount: number): string {
  return `Changes pricing for ${modelCount} ${modelCount === 1 ? 'model' : 'models'} from future runs. Past runs keep their price.`;
}
