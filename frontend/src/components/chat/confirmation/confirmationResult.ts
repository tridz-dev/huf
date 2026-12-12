import { useMemo } from 'react';
import type { MessageType } from '../types';
import { toolResultText } from '../flow-builder-cards/envelope';
import type { ToolConfirmation, ToolConfirmationState } from '@/services/toolConfirmation/toolConfirmationApi';

/** The recorded outcome of an approval (the persisted `confirmation_result` follow-up). */
export interface ConfirmationResolution {
  id: string;
  state: ToolConfirmationState;
  outcome: string | null;
  reason?: string | null;
  /** The parked call this outcome belongs to: the follow-up row's own `tool_call_id` (history rows only). */
  toolCallId?: string;
}

const FINAL_STATES: readonly string[] = ['executed', 'denied', 'expired', 'failed'];
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

/** Short human text for what happened, taken from the result payload (never the model-facing note). */
function outcomeText(state: string, result: unknown): string | null {
  if (typeof result === 'string' && result.trim()) return result.trim();
  if (isObj(result)) {
    const text = result.error ?? result.message ?? result.status;
    if (typeof text === 'string' && text.trim()) return text.trim();
  }
  return state === 'failed' ? 'The approved action did not complete.' : null;
}

/** Parse a tool-result / message text in any persisted shape into a resolution, or null if it is not one. */
export function parseConfirmationResult(raw: unknown): ConfirmationResolution | null {
  if (typeof raw === 'string' && !raw.includes('confirmation_result')) return null;
  const text = toolResultText(raw);
  if (!text || !text.includes('confirmation_result')) return null;
  try {
    const o: unknown = JSON.parse(text);
    if (!isObj(o) || o.type !== 'confirmation_result' || typeof o.id !== 'string') return null;
    const state = String(o.state ?? '');
    if (!FINAL_STATES.includes(state)) return null;
    return { id: o.id, state: state as ToolConfirmationState, outcome: outcomeText(state, o.result), reason: typeof o.reason === 'string' ? o.reason : null };
  } catch {
    return null;
  }
}

export const isConfirmationResult = (raw: unknown): boolean => parseConfirmationResult(raw) !== null;

/** All recorded outcomes found in a list of raw texts, keyed by approval id. */
export function collectResolutions(raws: Iterable<unknown>): Record<string, ConfirmationResolution> {
  const out: Record<string, ConfirmationResolution> = {};
  for (const raw of raws) {
    const r = parseConfirmationResult(raw);
    if (r) out[r.id] = r;
  }
  return out;
}

/** A request that has a recorded outcome is never pending again. */
export function applyResolution(c: ToolConfirmation, resolution?: ConfirmationResolution): ToolConfirmation {
  if (!resolution || FINAL_STATES.includes(c.state)) return c;
  return { ...c, state: resolution.state, outcome: resolution.outcome, reason: resolution.reason ?? c.reason ?? null };
}

/** Outcomes recorded in history (also after a reload): the matching approval card renders resolved. */
export function useConfirmationResolutions(messages: MessageType[]): Record<string, ConfirmationResolution> {
  return useMemo(() => {
    const out = collectResolutions(messages.flatMap((m) => [m.versions[0]?.content, ...(m.tools ?? []).map((t) => t.result)]));
    messages.forEach((m) => {
      const r = m.toolCallId ? parseConfirmationResult(m.versions[0]?.content) : null;
      if (r && m.toolCallId && out[r.id]) out[r.id] = { ...out[r.id], toolCallId: m.toolCallId };
    });
    return out;
  }, [messages]);
}
