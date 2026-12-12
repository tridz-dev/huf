import { call, db } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

export type DiscrepancyStatus = 'Open' | 'Acknowledged' | 'Resolved';
export type DiscrepancyField = 'input' | 'output' | 'cache_read' | 'cache_write';
export type PriceSourceKind = 'custom' | 'genai_prices' | 'litellm' | 'models_dev';

export interface PriceDiscrepancy {
  name: string;
  ai_model: string;
  field: DiscrepancyField;
  active_source: PriceSourceKind;
  active_rate: number | null;
  other_source: PriceSourceKind;
  other_rate: number | null;
  /** Capped at 99999 by the server. */
  diff_pct: number | null;
  first_seen: string | null;
  last_seen: string | null;
  status: DiscrepancyStatus;
  resolved_on: string | null;
  acknowledged_by: string | null;
  /** True when the active rate is 0 or missing; show "active price is 0" instead of the percentage. */
  active_zero: boolean;
}

export interface PriceCheckParams {
  status?: DiscrepancyStatus;
  aiModel?: string;
  includeResolved?: boolean;
  limit?: number;
  start?: number;
}

const BASE = 'huf.ai.price_sync.price_check';

export async function listDiscrepancies(params: PriceCheckParams = {}): Promise<PriceDiscrepancy[]> {
  try {
    const res = await call.get(`${BASE}.list_discrepancies`, {
      ...(params.status ? { status: params.status } : {}),
      ...(params.aiModel ? { ai_model: params.aiModel } : {}),
      ...(params.includeResolved ? { include_resolved: 1 } : {}),
      ...(params.limit ? { limit: params.limit } : {}),
      ...(params.start ? { start: params.start } : {}),
    });
    return (res?.message ?? []) as PriceDiscrepancy[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching price checks');
  }
}

export async function getModelDiscrepancies(aiModel: string): Promise<PriceDiscrepancy[]> {
  try {
    const res = await call.get(`${BASE}.get_model_discrepancies`, { ai_model: aiModel });
    return (res?.message ?? []) as PriceDiscrepancy[];
  } catch (error) {
    handleFrappeError(error, `Error fetching price checks for ${aiModel}`);
  }
}

export async function acknowledgeDiscrepancies(names: string[]): Promise<string[]> {
  try {
    const res = await call.post(`${BASE}.acknowledge`, { names });
    return (res?.message?.acknowledged ?? []) as string[];
  } catch (error) {
    handleFrappeError(error, 'Error acknowledging price checks');
  }
}

/** Price check settings, read-only here (edited on the Agent Settings form in Desk). */
export interface PriceCheckSettings {
  price_check_enabled?: 0 | 1;
  price_check_tolerance_pct?: number;
  price_check_tolerance_abs?: number;
  price_check_lookback_days?: number;
}

export async function getPriceCheckSettings(): Promise<PriceCheckSettings | null> {
  try {
    const doc = await db.getDoc('Agent Settings', 'Agent Settings');
    return doc as PriceCheckSettings;
  } catch (error) {
    handleFrappeError(error, 'Error fetching price check settings');
  }
}
