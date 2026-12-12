import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import type { GlobalPriceSource } from '@/types/agent.types';

export interface PriceSourceContext {
  provider: string;
  /** The provider's own setting: "Use global default" or a list choice. */
  setting: string;
  global_default: GlobalPriceSource;
  is_override: boolean;
  inherit: number;
  override: number;
  custom: number;
  by_source: Record<string, number>;
}

export interface GlobalPriceSettings {
  default: GlobalPriceSource;
  choices: GlobalPriceSource[];
  providers: Array<{ name: string; setting: GlobalPriceSource }>;
  counts: { models: number; global: number; provider: number; model: number; custom: number };
}

export async function getPriceSourceContext(provider: string): Promise<PriceSourceContext> {
  try {
    const res = await call.get('huf.huf.doctype.ai_provider.ai_provider.get_price_source_context', { provider });
    return res?.message as PriceSourceContext;
  } catch (error) {
    handleFrappeError(error, `Error fetching price source for ${provider}`);
  }
}

export async function getGlobalPriceSettings(): Promise<GlobalPriceSettings> {
  try {
    const res = await call.get('huf.huf.doctype.agent_settings.agent_settings.get_global_price_settings');
    return res?.message as GlobalPriceSettings;
  } catch (error) {
    handleFrappeError(error, 'Error fetching price settings');
  }
}

export async function setGlobalPriceSource(source: GlobalPriceSource): Promise<GlobalPriceSettings> {
  try {
    const res = await call.post('huf.huf.doctype.agent_settings.agent_settings.set_global_price_source', { source });
    return res?.message as GlobalPriceSettings;
  } catch (error) {
    handleFrappeError(error, 'Error changing the default price source');
  }
}
