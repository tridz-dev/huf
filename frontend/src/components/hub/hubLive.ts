import type { ToolCallEvent } from '@/hooks/useChatSocket';

/** Results worth showing as a card: a flow-builder envelope (or a draft copy result) or an approval request. */
const CARD_MARKER = /"render"|confirmation_request|"is_draft_copy"|"forked_from"|"validation_problems"/;

/**
 * The tool result carried by a live `tool_call_completed` socket event, as text for the card parser.
 * The server sends the result as an object (`tool_result`), or `{output: "<text>"}` when it was not one; the
 * `result` field is a JSON copy (cut to 1000 characters when the result was not an object), so it is only a fallback.
 */
export function liveToolResult(event: Pick<ToolCallEvent, 'type' | 'tool_result'> & { result?: unknown }): string | null {
  if (event.type !== 'tool_call_completed') return null;
  const raw = event.tool_result ?? event.result;
  if (raw == null) return null;
  const text = typeof raw === 'string' ? raw : JSON.stringify(raw);
  return CARD_MARKER.test(text) ? text : null;
}

/** Keep what is already shown unless the newer list is at least as complete (a saved fetch can lag behind live events). */
export function mergeToolResults(current: string[] | undefined, incoming: string[]): string[] {
  return incoming.length >= (current?.length ?? 0) ? incoming : (current as string[]);
}
