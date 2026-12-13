import { call } from '@/lib/frappe-sdk';

const API = 'huf.ai.huf_inference.api';

export interface HufInferenceBalance {
  balance_usd?: number | string;
  [key: string]: unknown;
}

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

export async function getBalance(): Promise<HufInferenceBalance> {
  const response = await call.get(`${API}.get_balance`);
  return (response?.message ?? {}) as HufInferenceBalance;
}

/** Connected means the stored key can read a balance; any failure reads as not connected. */
export async function getConnectionStatus(): Promise<HufInferenceStatus> {
  try {
    const balance = await getBalance();
    const raw = balance.balance_usd;
    const n = raw === undefined || raw === null ? NaN : Number(raw);
    return { connected: true, balance_usd: Number.isFinite(n) ? n : null };
  } catch {
    return { connected: false, balance_usd: null };
  }
}

export async function getRechargeLink(amountUsd: number): Promise<{ url?: string }> {
  const response = await call.post(`${API}.get_recharge_link`, { amount_usd: amountUsd });
  return (response?.message ?? {}) as { url?: string };
}

export async function getUsage(params: { from_?: string; to?: string; group_by?: string } = {}) {
  const response = await call.get(`${API}.get_usage`, params);
  return response?.message as Record<string, unknown>;
}

export async function disconnect(): Promise<void> {
  await call.post(`${API}.disconnect`);
}
