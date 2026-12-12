import type { ToolCallEvent} from '@/hooks/useChatSocket';
import type { ToolUIPart } from 'ai';
import { mapToolStatusToState } from '../utils';
import type { MessageType } from '../types';

/** Normalize socket event - backend may send `status`/`result` instead of `tool_status`/`tool_result` */
function normalizeToolCallEvent(raw: Record<string, unknown>): ToolCallEvent {
  const tool_status =
    (raw.tool_status as string) ?? (raw.status as string) ?? 'Queued';
  let tool_result = raw.tool_result as Record<string, unknown> | undefined;
  if (!tool_result && typeof raw.result === 'string') {
    try {
      const parsed = JSON.parse(raw.result);
      tool_result = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : undefined;
    } catch {
      tool_result = { output: raw.result };
    }
  }
  return {
    ...raw,
    agent_run_id: (raw.agent_run_id as string) ?? '',
    conversation_id: (raw.conversation_id as string) ?? '',
    message_id: (raw.message_id as string) ?? (raw.agent_run_id as string) ?? '',
    tool_call_id: (raw.tool_call_id as string) ?? '',
    tool_name: (raw.tool_name as string) ?? 'unknown',
    tool_status: tool_status as ToolCallEvent['tool_status'],
    tool_args: raw.tool_args as Record<string, unknown> | undefined,
    tool_result,
    error: (raw.error as string | null) ?? undefined,
  } as ToolCallEvent;
}

export function hasKeys(value: unknown): boolean {
  return !!value && typeof value === 'object' && Object.keys(value as object).length > 0;
}

export function safeParseJsonRecord(value: unknown): Record<string, unknown> {
  if (!value) return {};
  if (typeof value === 'object') return value as Record<string, unknown>;
  if (typeof value !== 'string') return {};

  try {
    const parsed = JSON.parse(value);
    if (parsed && typeof parsed === 'object') return parsed as Record<string, unknown>;
    return {};
  } catch {
    return {};
  }
}

function safeStringify(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** Terminal states where a tool's elapsed run time can be finalized. */
const TOOL_TERMINAL_STATES = new Set<ToolUIPart['state']>(['output-available', 'output-error']);

/**
 * Frontend-only approximation of tool duration: stamps `startedAt` the first time a tool
 * reaches "input-available" (running), then derives `durationMs` once it reaches a terminal
 * state. Not exact server timing, but close enough for a lightweight footnote display.
 */
function computeToolTiming(
  existing: { startedAt?: number; durationMs?: number } | undefined,
  newStatus: ToolUIPart['state']
): { startedAt?: number; durationMs?: number } {
  const startedAt = existing?.startedAt ?? (newStatus === 'input-available' ? Date.now() : undefined);
  let durationMs = existing?.durationMs;
  if (durationMs === undefined && TOOL_TERMINAL_STATES.has(newStatus) && startedAt !== undefined) {
    durationMs = Math.max(0, Date.now() - startedAt);
  }
  return { startedAt, durationMs };
}

export function upsertToolUpdateFromSocket(prev: MessageType[], rawEvent: ToolCallEvent | Record<string, unknown>): MessageType[] {
  const event = normalizeToolCallEvent(
    typeof rawEvent?.type === 'string' ? (rawEvent as Record<string, unknown>) : (rawEvent as Record<string, unknown>)
  );

  // Skip events with no meaningful identifiers
  if (!event.tool_call_id && !event.tool_name) return prev;
  const displayName = event.tool_name && event.tool_name !== 'unknown' ? event.tool_name : 'Tool';

  const parsedArgs = safeParseJsonRecord(event.tool_args);
  const parsedResult = event.tool_result ? safeStringify(event.tool_result) : undefined;
  const newStatus = mapToolStatusToState(event.tool_status) as ToolUIPart['state'];

  // Find message: 1) by agent_run_id, 2) by tool_call_id in any message's tools
  let messageIndex = event.agent_run_id
    ? prev.findIndex((msg) => msg.key === event.agent_run_id)
    : -1;
  if (messageIndex < 0 && event.tool_call_id) {
    messageIndex = prev.findIndex(
      (msg) => msg.tools?.some((t: { tool_call_id?: string }) => t.tool_call_id === event.tool_call_id)
    );
  }

  // Update existing assistant message
  if (messageIndex >= 0) {
    const message = prev[messageIndex];
    const existingTools = message.tools || [];
    let toolIndex = event.tool_call_id
      ? existingTools.findIndex((t: { tool_call_id?: string }) => t.tool_call_id === event.tool_call_id)
      : -1;
    // Only fall back to name-based matching when the event itself carries no
    // tool_call_id (older/incomplete events). If the event *does* have an id
    // but it doesn't match any existing tool, this is a genuinely new call
    // (e.g. the same tool invoked twice in one turn) — matching by name here
    // would silently overwrite the earlier call's args/result.
    if (toolIndex < 0 && !event.tool_call_id) {
      toolIndex = existingTools.findIndex(
        (t: { name?: string }) => t.name === displayName || t.name === event.tool_name
      );
    }

    const existingTool = toolIndex >= 0 ? existingTools[toolIndex] : undefined;
    const { startedAt, durationMs } = computeToolTiming(existingTool, newStatus);

    const updatedTool = {
      tool_call_id: event.tool_call_id,
      name: displayName,
      description: displayName,
      status: newStatus,
      // Later lifecycle events (completed/failed) often omit tool_args; keep the
      // arguments the started event delivered rather than resetting to {}.
      parameters: hasKeys(parsedArgs) ? parsedArgs : (existingTool?.parameters ?? parsedArgs),
      result: event.tool_status === 'Completed' ? parsedResult : undefined,
      error: event.tool_status === 'Failed' ? (event.error || parsedResult) : undefined,
      startedAt,
      durationMs,
    };

    const updatedTools = [...existingTools];
    if (toolIndex >= 0) updatedTools[toolIndex] = updatedTool;
    else updatedTools.push(updatedTool);

    const isImageGeneration = event.tool_name === 'generate_image' && event.type === 'tool_call_started';

    const updated = [...prev];
    updated[messageIndex] = {
      ...message,
      kind: isImageGeneration ? 'Image' : message.kind,
      tools: updatedTools,
    };
    return updated;
  }

  // Don't create new message if we have no agent_run_id (completed event without started)
  if (!event.agent_run_id) return prev;

  const { startedAt, durationMs } = computeToolTiming(undefined, newStatus);
  const updatedTool = {
    tool_call_id: event.tool_call_id,
    name: displayName,
    description: displayName,
    status: newStatus,
    parameters: parsedArgs,
    result: event.tool_status === 'Completed' ? parsedResult : undefined,
    error: event.tool_status === 'Failed' ? (event.error || parsedResult) : undefined,
    startedAt,
    durationMs,
  };

  const isImageGeneration = event.tool_name === 'generate_image' && event.type === 'tool_call_started';
  const newMessage: MessageType = {
    key: event.agent_run_id,
    from: 'assistant',
    agentRunId: event.agent_run_id,
    kind: isImageGeneration ? 'Image' : undefined,
    versions: [
      {
        id: event.message_id || event.agent_run_id,
        content: '',
      },
    ],
    tools: [updatedTool],
  };
  return [...prev, newMessage];
}
