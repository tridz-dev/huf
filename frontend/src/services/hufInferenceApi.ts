import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

const API = 'huf.ai.huf_inference.api';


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

export interface HufInferenceStatus {
  connected: boolean;
  balance_usd: number | null;
}

/** Extract the human message from a frappe-js-sdk error (throw() payload or plain Error). */
export function hufInferenceErrorMessage(err: unknown): string {
  const e = err as {
    message?: string;
    exception?: string;
    _server_messages?: string;
    response?: { data?: { _server_messages?: string; exception?: string } };
  };
  const raw = e?._server_messages ?? e?.response?.data?._server_messages;
  if (raw) {
    try {
      const first = JSON.parse(JSON.parse(raw)[0]) as { message?: string };
      if (first.message) return first.message.replace(/<[^>]*>/g, '');
    } catch {
      /* fall through */
    }
  }
  const exc = e?.exception ?? e?.response?.data?.exception;
  if (exc) return String(exc).split(': ').slice(1).join(': ') || String(exc);
  return e?.message || 'Something went wrong. Please try again.';
}

export async function requestOtp(email: string): Promise<void> {
  await call.post(`${API}.request_otp`, { email });
}

export async function verifyAndConnect(
  email: string,
  code: string,
): Promise<{ connected: true; models: number }> {
  const response = await call.post(`${API}.verify_and_connect`, { email, code });
  const result = response?.message as { connected?: boolean; models?: number } | undefined;
  if (!result?.connected) throw new Error('Connection was not confirmed. Please try again.');
  return { connected: true, models: result.models ?? 0 };
}

export async function getHufBalance(): Promise<HufBalance> {
  try {
    const res = await call.get(`${API}.get_balance`);
    return res.message as HufBalance;
  } catch (error) {
    handleFrappeError(error, 'Error fetching HUF Inference balance');
  }
}

export async function getHufRechargeLink(amountUsd: number): Promise<{ url: string; expires_at?: string }> {
  try {
    const res = await call.post(`${API}.get_recharge_link`, { amount_usd: amountUsd });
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
    const res = await call.get(`${API}.get_usage`, {
      group_by: params.groupBy,
      ...(params.from ? { from_: params.from } : {}),
      ...(params.to ? { to: params.to } : {}),
    });
    return ((res.message as { data?: UsageRow[] })?.data ?? []) as UsageRow[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching HUF Inference usage');
  }
}

/** Connected means the stored key can read a balance; any failure reads as not connected. */
export async function getConnectionStatus(): Promise<HufInferenceStatus> {
  try {
    const balance = await getHufBalance();
    return { connected: true, balance_usd: microsToUsd(balance.balance_usd_micros) };
  } catch {
    return { connected: false, balance_usd: null };
  }
}

export async function disconnect(): Promise<void> {
  await call.post(`${API}.disconnect`);
}
