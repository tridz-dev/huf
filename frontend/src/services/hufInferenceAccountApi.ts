import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

const BASE = 'huf.ai.huf_inference.api';

export interface HufBalance {
  balance_usd_micros: number;
  reserved_usd_micros: number;
  currency: string;
  low_balance_threshold: number;
}

export type UsageGroupBy = 'model' | 'agent' | 'run' | 'day';

export interface UsageRow {
  key: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  charge_usd_micros: number;
  errors: number;
  p50_latency_ms: number;
}

export const microsToUsd = (micros: number): number => micros / 1_000_000;

export async function getHufBalance(): Promise<HufBalance> {
  try {
    const res = await call.get(`${BASE}.get_balance`);
    return res.message as HufBalance;
  } catch (error) {
    handleFrappeError(error, 'Error fetching HUF Inference balance');
  }
}

export async function getHufRechargeLink(amountUsd: number): Promise<{ url: string; expires_at?: string }> {
  try {
    const res = await call.post(`${BASE}.get_recharge_link`, { amount_usd: amountUsd });
    return res.message as { url: string; expires_at?: string };
  } catch (error) {
    handleFrappeError(error, 'Error creating recharge link');
  }
}

export async function getHufUsage(params: {
  groupBy: UsageGroupBy;
  from?: string;
  to?: string;
}): Promise<UsageRow[]> {
  try {
    const res = await call.get(`${BASE}.get_usage`, {
      group_by: params.groupBy,
      ...(params.from ? { from_: params.from } : {}),
      ...(params.to ? { to: params.to } : {}),
    });
    return ((res.message as { data?: UsageRow[] })?.data ?? []) as UsageRow[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching HUF Inference usage');
  }
}
