import { plainToolName } from '@/lib/knowledge/toolGroupSummary';
import type { MessageType } from '../types';

type StreamTool = NonNullable<MessageType['tools']>[number];

/** The `tool_call` stream chunk payload: the call is announced before the tool runs. */
export interface StreamToolCall {
  id?: string;
  function?: { name?: string; arguments?: unknown };
}

export const KNOWLEDGE_SEARCH_TOOL = 'knowledge_search_tool';

function parseArgs(raw: unknown): Record<string, unknown> {
  if (raw && typeof raw === 'object') return raw as Record<string, unknown>;
  if (typeof raw !== 'string' || !raw) return {};
  try {
    const v = JSON.parse(raw);
    return v && typeof v === 'object' ? (v as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

/** Adds a running row for a streamed tool call (deduped by call id). */
export function addStreamToolCall(tools: StreamTool[] | undefined, call: StreamToolCall, now = Date.now()): StreamTool[] {
  const list = tools ?? [];
  const name = call.function?.name;
  if (!name) return list;
  const id = call.id || `stream-${name}-${list.length}`;
  if (list.some((t) => t.tool_call_id === id)) return list;
  return [...list, { tool_call_id: id, name, description: '', status: 'input-available', parameters: parseArgs(call.function?.arguments), result: undefined, error: undefined, startedAt: now }];
}

/** Marks every still-running streamed tool done (the model moved on, so the tools finished). */
export function settleStreamTools(tools: StreamTool[] | undefined, now = Date.now()): StreamTool[] | undefined {
  if (!tools?.some((t) => t.status === 'input-available' || t.status === 'input-streaming')) return tools;
  return tools.map((t) => (t.status === 'input-available' || t.status === 'input-streaming'
    ? { ...t, status: 'output-available' as const, durationMs: t.startedAt ? Math.max(0, now - t.startedAt) : undefined }
    : t));
}

/** Row title: a running knowledge search reads as plain language instead of the tool name. */
export function toolTitle(name: string, state: string): string {
  if (name === KNOWLEDGE_SEARCH_TOOL && (state === 'input-available' || state === 'input-streaming')) return 'Searching knowledge...';
  return plainToolName(name);
}

/** Hides `[n]` markers (and a half-typed `[1`) until citations can render them as pills. Code is left alone. */
export function hideCitationMarkers(text: string): string {
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`)/g)
    .map((part, i) => (i % 2 === 1 ? part : part.replace(/\s?\[\d{1,3}\](?!\()/g, '').replace(/\s?\[\d{0,3}$/, '')))
    .join('');
}

export type ToolsUpdater = (fn: (tools: MessageType['tools']) => MessageType['tools']) => void;

/** Shallow-merge `patch` into the message with this key. */
export const patchMessage = (setMessages: (fn: (prev: MessageType[]) => MessageType[]) => void, key: string, patch: Partial<MessageType>) =>
  setMessages((prev) => prev.map((m) => (m.key === key ? { ...m, ...patch } : m)));

/** Updater for one message's tools inside a messages state setter. */
export const toolsUpdater = (setMessages: (fn: (prev: MessageType[]) => MessageType[]) => void, key: string): ToolsUpdater => (fn) =>
  setMessages((prev) => prev.map((m) => (m.key === key ? { ...m, tools: fn(m.tools) } : m)));

/** sendMessage options that keep a message's tool rows in step with the stream. */
export const streamToolHandlers = (update?: ToolsUpdater) => ({
  onToolCall: (c: StreamToolCall) => update?.((t) => addStreamToolCall(t, c)),
  onToolsSettled: () => update?.((t) => settleStreamTools(t)),
  onDecisionTrace: (trace: unknown) => update?.((t) => attachDecisionTrace(t, trace)),
});

/** The decide tool registered by huf/ai/decision/decide_tool is named `decide_<policy slug>`. */
export const isDecideToolName = (name: string): boolean => /^decide_/.test(name);

/**
 * Decision branch: a `decision.trace` payload belongs to the newest decide row that has not
 * produced a result yet. The trace is stored under `decision_trace` so the chip renderer reads one shape.
 */
export function attachDecisionTrace(tools: StreamTool[] | undefined, trace: unknown): StreamTool[] | undefined {
  if (!tools || !trace || typeof trace !== 'object') return tools;
  for (let i = tools.length - 1; i >= 0; i -= 1) {
    const t = tools[i];
    if (t.result === undefined && isDecideToolName(t.name)) {
      const next = tools.slice();
      next[i] = { ...t, result: JSON.stringify({ decision_trace: trace }) };
      return next;
    }
  }
  return tools;
}
