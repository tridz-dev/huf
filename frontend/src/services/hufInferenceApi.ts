import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import type { RechargeTerms } from '@/components/hufInference/walletCopy';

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

type BalanceReply = HufBalance | { connected: false };

export async function getHufBalance(): Promise<HufBalance> {
  try {
    const res = await call.get(`${API}.get_balance`);
    const message = res.message as BalanceReply;
    if ('connected' in message && message.connected === false) {
      throw new Error('HUF Wallet is not connected');
    }
    return message as HufBalance;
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
    const res = await call.get(`${API}.get_balance`);
    const message = res.message as BalanceReply;
    if ('connected' in message && message.connected === false) {
      return { connected: false, balance_usd: null };
    }
    return { connected: true, balance_usd: microsToUsd((message as HufBalance).balance_usd_micros) };
  } catch {
    return { connected: false, balance_usd: null };
  }
}

/** The gateway's public recharge fee terms, or null when unavailable (the preview is then hidden). */
export async function getRechargeTerms(): Promise<RechargeTerms | null> {
  try {
    const res = await call.get(`${API}.get_recharge_terms`);
    const m = res.message as Partial<RechargeTerms> | undefined;
    const ok = (v: unknown) => typeof v === 'number' && Number.isFinite(v) && v >= 0;
    if (m && ok(m.fee_bps) && ok(m.fee_fixed_micros) && ok(m.min_recharge_micros) && ok(m.gst_bps) && (m.fx_inr_per_usd_micros === undefined || ok(m.fx_inr_per_usd_micros))) {
      return m as RechargeTerms;
    }
    return null;
  } catch {
    return null;
  }
}

export async function disconnect(): Promise<void> {
  await call.post(`${API}.disconnect`);
}

export interface RechargeOrder {
  order_id: string;
  key_id: string;
  amount: number;
  currency: string;
  base_paise: number;
  gst_paise: number;
  credit_usd_micros: number;
  fee_usd_micros: number;
  mock?: boolean;
}

export interface HufPayment {
  [key: string]: unknown;
}

/** Throws an Error with code='not_supported' when the gateway lacks the order endpoint. */
export async function createRechargeOrder(amountUsd: number): Promise<RechargeOrder> {
  try {
    const res = await call.post(`${API}.create_recharge_order`, { amount_usd: amountUsd });
    return res.message as RechargeOrder;
  } catch (error) {
    const e = error as { httpStatus?: number; status?: number; response?: { status?: number } };
    const status = e?.httpStatus ?? e?.status ?? e?.response?.status;
    const text = `${hufInferenceErrorMessage(error)} ${(error as { exception?: string })?.exception ?? ''}`;
    if (status === 404 || /not_supported|\b404\b/i.test(text)) {
      const err = new Error('Recharge orders are not supported by the gateway.') as Error & { code: string };
      err.code = 'not_supported';
      throw err;
    }
    throw error;
  }
}

export async function completeMockPayment(orderId: string): Promise<void> {
  await call.post(`${API}.complete_mock_payment`, { order_id: orderId });
}

export async function getHufPayments(): Promise<HufPayment[]> {
  try {
    const res = await call.get(`${API}.get_payments`);
    const m = res.message as { data?: HufPayment[] } | HufPayment[] | undefined;
    return Array.isArray(m) ? m : (m?.data ?? []);
  } catch (error) {
    handleFrappeError(error, 'Error fetching HUF Inference payments');
  }
}
