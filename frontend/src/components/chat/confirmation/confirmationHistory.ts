import { parseConfirmationRequest, type ToolConfirmation, type ToolConfirmationState } from '@/services/toolConfirmation/toolConfirmationApi';
import type { MessageType } from '../types';

/**
 * The backend records an approval twice: a `confirmation_request` Tool Result
 * (state "pending" at creation) and, once decided, a `confirmation_result`
 * follow-up (a Tool Result with the call id, or a system note when there is
 * none). The follow-up is bookkeeping for the model, not a chat message: it is
 * removed from the transcript and its state is applied to the request card.
 */
export interface ConfirmationOutcome {
  id: string;
  state: ToolConfirmationState;
}

const RESOLVED: ToolConfirmationState[] = ['executed', 'denied', 'failed', 'expired', 'approved'];

function asOutcome(value: unknown): ConfirmationOutcome | null {
  if (!value || typeof value !== 'object') return null;
  const o = value as Record<string, unknown>;
  if (typeof o.id !== 'string' || typeof o.state !== 'string') return null;
  if (o.type !== undefined && o.type !== 'confirmation_result') return null;
  return RESOLVED.includes(o.state as ToolConfirmationState) ? { id: o.id, state: o.state as ToolConfirmationState } : null;
}

/** Reads a stored follow-up: JSON `confirmation_result`, or the system note `[Confirmation <state>: tool 'x'] ... {json}`. */
export function parseConfirmationOutcome(raw: unknown): ConfirmationOutcome | null {
  if (typeof raw !== 'string') return null;
  const text = raw.trim();
  if (text.startsWith('{') && text.includes('confirmation_result')) {
    try {
      const o = JSON.parse(text);
      return o?.type === 'confirmation_result' ? asOutcome(o) : null;
    } catch {
      return null;
    }
  }
  if (/^\[Confirmation \w+: tool /.test(text)) {
    const start = text.indexOf('{"id"');
    if (start < 0) return null;
    try {
      return asOutcome(JSON.parse(text.slice(start)));
    } catch {
      return null;
    }
  }
  return null;
}

function messageOutcome(message: MessageType): ConfirmationOutcome | null {
  return parseConfirmationOutcome(message.versions[0]?.content)
    ?? (message.tools?.length === 1 ? parseConfirmationOutcome(message.tools[0].result) : null);
}

export interface ConfirmationHistory {
  /** Messages without the `confirmation_result` follow-ups. */
  messages: MessageType[];
  /** The decided state per confirmation id. */
  outcomes: Record<string, ConfirmationOutcome>;
}

export function extractConfirmationOutcomes(messages: MessageType[]): ConfirmationHistory {
  const outcomes: Record<string, ConfirmationOutcome> = {};
  const kept: MessageType[] = [];
  for (const message of messages) {
    const outcome = messageOutcome(message);
    if (outcome) {
      outcomes[outcome.id] = outcome;
      continue;
    }
    // A follow-up merged into a message with other tool rows: drop only that row.
    if (message.tools?.some((t) => parseConfirmationOutcome(t.result))) {
      const tools = message.tools.filter((t) => {
        const o = parseConfirmationOutcome(t.result);
        if (o) outcomes[o.id] = o;
        return !o;
      });
      kept.push({ ...message, tools });
      continue;
    }
    kept.push(message);
  }
  return { messages: kept, outcomes };
}

/**
 * Latest state per confirmation id for the cards: what the request rows in
 * history say, overlaid with the decided outcomes, overlaid with live state
 * (unless live state is still pending while history already shows a decision).
 */
export function resolveConfirmations(
  messages: MessageType[],
  outcomes: Record<string, ConfirmationOutcome>,
  live: Record<string, ToolConfirmation>
): Record<string, ToolConfirmation> {
  const result: Record<string, ToolConfirmation> = {};
  for (const message of messages) {
    if (message.kind !== 'Tool Result') continue;
    const parsed = parseConfirmationRequest(message.versions[0]?.content ?? message.tools?.[0]?.result)
      ?? parseConfirmationRequest(message.tools?.[0]?.result);
    if (!parsed) continue;
    const outcome = outcomes[parsed.id];
    result[parsed.id] = outcome ? { ...parsed, state: outcome.state } : parsed;
  }
  for (const [id, confirmation] of Object.entries(live)) {
    const outcome = outcomes[id];
    result[id] = outcome && confirmation.state === 'pending' ? { ...confirmation, state: outcome.state } : confirmation;
  }
  return result;
}

/** State of the approval a tool row's result describes (`null` when it is not an approval request). */
export function approvalStateOf(result: unknown, resolved: Record<string, ToolConfirmation>): ToolConfirmationState | null {
  const parsed = parseConfirmationRequest(result);
  if (!parsed) return null;
  return resolved[parsed.id]?.state ?? parsed.state;
}
