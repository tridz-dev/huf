import type { MessageType } from '../types';

type LiveTool = NonNullable<MessageType['tools']>[number];

export function reconcileLiveTools(
  mappedGroups: MessageType[],
  remainingTempMessages: MessageType[],
  isPendingRunMessage: (msg: MessageType) => boolean,
  messageContent: (msg: MessageType) => string
): MessageType[] {
  // A live bubble keeps its tools until its run is persisted. Once the persisted "Tool Result" rows carry the same
  // calls (the refresh after an approval decision), showing both renders the same "Ran N tools" group twice: strip
  // the calls the persisted messages already hold, and drop the bubble when nothing else is left in it.
  const merged = dropToolsHeldByToolRows(mappedGroups);
  const persistedCallIds = new Set(merged.flatMap((m) => (m.tools ?? []).map((t) => t.tool_call_id)));
  // The live event id (the model's call id) can differ from the id on the stored row, so a call also counts as
  // persisted when a stored call has the same tool name and arguments (each stored call matches at most once).
  const persistedByShape = new Map<string, number>();
  merged.forEach((m) =>
    (m.tools ?? []).forEach((t) => {
      const key = toolShapeKey(t);
      persistedByShape.set(key, (persistedByShape.get(key) ?? 0) + 1);
    })
  );
  // Calls matched by id use up their stored twin first, so an id match never lets another live call borrow it.
  remainingTempMessages.forEach((msg) =>
    (msg.tools ?? []).forEach((t) => {
      if (!persistedCallIds.has(t.tool_call_id)) return;
      const key = toolShapeKey(t);
      persistedByShape.set(key, Math.max(0, (persistedByShape.get(key) ?? 0) - 1));
    })
  );
  const isPersistedCall = (t: NonNullable<MessageType['tools']>[number]): boolean => {
    if (persistedCallIds.has(t.tool_call_id)) return true;
    const key = toolShapeKey(t);
    const left = persistedByShape.get(key) ?? 0;
    if (left <= 0) return false;
    persistedByShape.set(key, left - 1);
    return true;
  };
  const dedupedTemp = remainingTempMessages.flatMap((msg) => {
    if (!msg.tools?.length || isPendingRunMessage(msg)) return [msg];
    const tools = msg.tools.filter((t) => !isPersistedCall(t));
    if (tools.length === msg.tools.length) return [msg];
    if (tools.length) return [{ ...msg, tools }];
    return messageContent(msg).trim() ? [{ ...msg, tools: undefined }] : [];
  });
  return placeLiveBubbles(merged, dedupedTemp);
}

const TOOL_RUNNING_STATES = new Set<string>(['input-streaming', 'input-available']);

/**
 * A live bubble re-keys to the persisted answer row, and every persisted "Tool Result" row of the run also
 * inherits the live calls, so after the approval refresh the same calls sit on the tool rows AND on the answer
 * (two identical "Ran N tools" groups; a reload shows one because nothing is inherited then). Keep each call on
 * the tool-row group only, and carry the finished state over when the tool row still holds the running one.
 */
export function dropToolsHeldByToolRows(messages: MessageType[]): MessageType[] {
  const held = new Map<string, LiveTool>();
  messages.forEach((m) => {
    if (m.kind !== 'Tool Result') return;
    (m.tools ?? []).forEach((t) => held.set(t.tool_call_id, t));
  });
  if (held.size === 0) return messages;
  const finished = new Map<string, LiveTool>();
  const stripped = messages.map((m) => {
    if (m.kind === 'Tool Result' || !m.tools?.length) return m;
    const kept = m.tools.filter((t) => {
      const twin = held.get(t.tool_call_id);
      if (!twin) return true;
      if (TOOL_RUNNING_STATES.has(twin.status) && !TOOL_RUNNING_STATES.has(t.status)) finished.set(t.tool_call_id, t);
      return false;
    });
    if (kept.length === m.tools.length) return m;
    return { ...m, tools: kept.length ? kept : undefined };
  });
  if (finished.size === 0) return stripped;
  return stripped.map((m) => {
    if (m.kind !== 'Tool Result' || !m.tools?.some((t) => finished.has(t.tool_call_id))) return m;
    return {
      ...m,
      tools: m.tools.map((t) => {
        const done = finished.get(t.tool_call_id);
        return done ? { ...t, status: done.status, result: done.result ?? t.result, error: done.error ?? t.error } : t;
      }),
    };
  });
}

function stableStringify(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`;
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    return `{${Object.keys(obj).sort().map((k) => `${JSON.stringify(k)}:${stableStringify(obj[k])}`).join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
}

export function toolShapeKey(t: { name?: string; parameters?: unknown }): string {
  return `${t.name ?? ''}|${stableStringify(t.parameters ?? {})}`;
}

const TOOL_ROW_KINDS = new Set(['Tool Result', 'Tool Call']);

/**
 * Put each live bubble of a run before the persisted plain assistant rows of that same run (the approval
 * follow-up is created after the original answer), so the live order matches the order after a reload.
 * Bubbles with no such row, and runs not persisted yet, stay at the end.
 */
export function placeLiveBubbles(merged: MessageType[], live: MessageType[]): MessageType[] {
  const result = [...merged];
  const tail: MessageType[] = [];
  for (const bubble of live) {
    const runId = bubble.agentRunId ?? (bubble.from === 'assistant' ? bubble.key : undefined);
    const at = runId
      ? result.findIndex(
          (m) => m.from === 'assistant' && m.agentRunId === runId && !TOOL_ROW_KINDS.has(m.kind ?? '')
        )
      : -1;
    if (at < 0) tail.push(bubble);
    else result.splice(at, 0, bubble);
  }
  return [...result, ...tail];
}
