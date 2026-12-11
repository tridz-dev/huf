import type { ToolCallEvent } from '@/hooks/useChatSocket';
import { toolResultText } from '@/components/chat/flow-builder-cards/envelope';
import { dedupeCardResults } from './hubCardResults';

/** Results worth showing as a card: a flow-builder envelope (or a draft copy result) or an approval request. */
const CARD_MARKER = /"render"|confirmation_request|"is_draft_copy"|"forked_from"|"validation_problems"/;

/**
 * The tool result carried by a live `tool_call_completed` socket event, as text for the card parser.
 * The server sends the result as an object (`tool_result`), or `{output: "<text>"}` when it was not one; the
 * `result` field is a JSON copy (cut to 1000 characters when the result was not an object), so it is only a fallback.
 * The wrapper is unwrapped before the marker check: inside `{output: "<json>"}` the quotes are escaped, so the
 * markers would not match on the wrapped text and a diff, validation or draft card would be dropped.
 */
export function liveToolResult(event: Pick<ToolCallEvent, 'type' | 'tool_result'> & { result?: unknown }): string | null {
  if (event.type !== 'tool_call_completed') return null;
  const raw = event.tool_result ?? event.result;
  if (raw == null) return null;
  const text = toolResultText(raw) ?? (typeof raw === 'string' ? raw : JSON.stringify(raw));
  return CARD_MARKER.test(text) ? text : null;
}

/**
 * Add newer results to what is shown. The live list holds cards only and the saved list every tool result, so
 * they are combined by what each card is of (never by count): nothing shown is lost and no card shows twice.
 */
export function mergeToolResults(current: string[] | undefined, incoming: string[]): string[] {
  return dedupeCardResults([...(current ?? []), ...incoming]);
}
