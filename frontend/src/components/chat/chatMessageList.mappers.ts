import type { NewAgentMessageEvent} from '@/hooks/useChatSocket';
import type { AgentRunStatusResponse, ChatMessage, PendingConversationRun } from '@/services/chatApi';
import type { ToolUIPart } from 'ai';
import { reconcileLiveTools } from './realtime/toolDedupe';
import { mapToolStatusToState } from './utils';
import type { MessageType } from './types';
import { getFileTypeInfo } from '@/utils/fileTypeUtils';
import { hasKeys, safeParseJsonRecord, upsertToolUpdateFromSocket } from './message/toolSocketUpsert';
import { CANONICAL_RUN_STATUSES, upsertAgentRunStatusFromSocket } from './message/runStatusSocketUpsert';
export { upsertToolUpdateFromSocket, upsertAgentRunStatusFromSocket };

// Reasoning text is streamed client-side only and is NOT persisted on the server.
// When ChatMessageList remounts (e.g. after new-conversation navigation), prev=[],
// so the normal key-based lookup loses the reasoning. This cache bridges the gap:
// ChatInput writes here when streaming ends; the mapper reads it as a fallback.
const _reasoningCache = new Map<string, string>();
export function cacheReasoning(messageId: string, reasoning: string): void {
  _reasoningCache.set(messageId, reasoning);
}
function consumeReasoningCache(messageId: string): string | undefined {
  const r = _reasoningCache.get(messageId);
  if (r !== undefined) _reasoningCache.delete(messageId);
  return r;
}

export function upsertAgentMessageFromSocket(prev: MessageType[], event: NewAgentMessageEvent): MessageType[] {
  let messageIndex = prev.findIndex((msg) => msg.versions.some((v) => v.id === event.message_id));

  if (messageIndex < 0 && event.agent_run_id) {
    messageIndex = prev.findIndex((msg) => msg.key === event.agent_run_id);
  }

  if (messageIndex >= 0) {
    const updated = [...prev];
    const existing = updated[messageIndex];
    updated[messageIndex] = {
      ...existing,
      key: event.message_id,
      kind: event.kind,
      generatedImage: event.generated_image,
      generatedAudio: event.generated_audio,
      generatedVideo: event.generated_video,
      injected_memories: event.injected_memories,
      agentRunId: event.agent_run_id || existing.agentRunId,
      runStatus: undefined,
      error: undefined,
      versions: existing.versions.map((v) =>
        v.id === event.message_id || v.id === event.agent_run_id
          ? { ...v, id: event.message_id, content: event.content ?? v.content }
          : v
      ),
    };
    return updated;
  }

  const newMessage: MessageType = {
    key: event.message_id,
    from: 'assistant',
    kind: event.kind,
    generatedImage: event.generated_image,
    generatedAudio: event.generated_audio,
    generatedVideo: event.generated_video,
    injected_memories: event.injected_memories,
    agentRunId: event.agent_run_id,
    versions: [
      {
        id: event.message_id,
        content: event.content || '',
      },
    ],
  };
  return [...prev, newMessage];
}

/**
 * Apply a polled agent run status as the same state transition the socket
 * handlers would produce. Reuses the socket mappers so the reconciliation
 * logic stays in one place:
 * - the run status event updates the pending bubble (keyed by agent_run_id);
 * - on Success with an agent_message_id, the follow-up new message event
 *   reconciles the bubble with the persisted Agent Message.
 */
export function applyPolledRunStatus(
  prev: MessageType[],
  poll: AgentRunStatusResponse,
  conversationId: string
): MessageType[] {
  // Ignore status payloads that belong to another conversation.
  if (poll.conversation_id && poll.conversation_id !== conversationId) {
    return prev;
  }

  const eventConversationId = poll.conversation_id ?? conversationId;

  const withStatus = upsertAgentRunStatusFromSocket(prev, {
    type: 'agent_run_status',
    agent_run_id: poll.agent_run_id,
    conversation_id: eventConversationId,
    status: poll.status,
    response: poll.response ?? undefined,
    error: poll.error ?? undefined,
    agent_message_id: poll.agent_message_id ?? undefined,
    runtime_name: poll.runtime_name ?? undefined,
  });

  if (poll.status === 'Success' && poll.agent_message_id) {
    return upsertAgentMessageFromSocket(withStatus, {
      type: 'new_agent_message',
      conversation_id: eventConversationId,
      message_id: poll.agent_message_id,
      content: poll.response ?? '',
      agent_run_id: poll.agent_run_id,
    });
  }

  return withStatus;
}

const TOOL_RESULT_MARKER = '**Tool Result:**';

/**
 * A persisted `Tool Result` message stores a narrative ("Requesting Tool: X /
 * Arguments: ... / **Tool Result:** <payload>"). Only the payload is the tool's
 * result; the call name and arguments are shown from their own fields, so the
 * narrative scaffolding (and its literal `**`) must not reach the tool row.
 */
export function extractToolPayload(content: string | undefined | null): string | undefined {
  if (content === undefined || content === null) return undefined;
  const at = content.indexOf(TOOL_RESULT_MARKER);
  if (at >= 0) return content.slice(at + TOOL_RESULT_MARKER.length).trim();
  return content;
}

/** True for a row that only carries tool calls (persisted `Tool Result` record). */
export function isToolOnlyRow(message: MessageType): boolean {
  return message.from === 'assistant' && message.kind === 'Tool Result' && !!message.tools?.length;
}

/**
 * Group rows that belong to one answer: tool-only rows stay with the assistant
 * row that follows them, so the tool activity renders inside its answer instead
 * of as a detached transcript row (U-03). Returns index groups in order.
 */
export function groupTurnRows(messages: MessageType[]): number[][] {
  const groups: number[][] = [];
  let open: number[] | null = null;
  messages.forEach((message, index) => {
    if (isToolOnlyRow(message)) {
      if (!open) {
        open = [];
        groups.push(open);
      }
      open.push(index);
      return;
    }
    if (open && message.from === 'assistant') {
      open.push(index);
      open = null;
      return;
    }
    open = null;
    groups.push([index]);
  });
  return groups;
}

const PENDING_RUN_STATUSES = new Set<MessageType['runStatus']>(['Queued', 'Started', 'Waiting Authentication']);

function isPendingRunMessage(msg: MessageType): boolean {
  return PENDING_RUN_STATUSES.has(msg.runStatus);
}

type PendingRunStatus = 'Queued' | 'Started' | 'Waiting Authentication';

function normalizeRunStatus(status: string): PendingRunStatus | null {
  const normalized = CANONICAL_RUN_STATUSES[status.trim().toLowerCase()];
  if (normalized === 'Queued' || normalized === 'Started' || normalized === 'Waiting Authentication') {
    return normalized;
  }
  return null;
}

export function filterMessagesForConversation(
  conversationItems: ChatMessage[],
  conversationId: string
): ChatMessage[] {
  return conversationItems.filter((item) => item.conversation === conversationId);
}

export function hasStaleConversationItems(
  conversationItems: ChatMessage[],
  conversationId: string
): boolean {
  return (
    conversationItems.length > 0 &&
    !conversationItems.some((item) => item.conversation === conversationId)
  );
}

function messageContent(msg: MessageType): string {
  return msg.versions[0]?.content?.trim() ?? '';
}

function hasPersistedUserForRun(
  run: PendingConversationRun,
  conversationItems: ChatMessage[],
  prev: MessageType[]
): boolean {
  const prompt = run.prompt?.trim();
  if (!prompt) {
    return false;
  }

  if (
    conversationItems.some(
      (item) =>
        !item.isAgent &&
        (item.agentRun === run.name || item.content?.trim() === prompt)
    )
  ) {
    return true;
  }

  return prev.some(
    (msg) =>
      msg.from === 'user' &&
      (msg.agentRunId === run.name || messageContent(msg) === prompt)
  );
}

function isHydratedUserMessageKey(key: string): boolean {
  return key.startsWith('pending-user-');
}

/**
 * Rebuild pending user/assistant bubbles from open Agent Run records.
 * Idempotent: skips runs already represented in prev or conversationItems.
 */
export function mergePendingRunsIntoMessages(
  prev: MessageType[],
  runs: PendingConversationRun[],
  conversationItems: ChatMessage[]
): MessageType[] {
  if (runs.length === 0) {
    return prev;
  }

  const completedAssistantRunIds = new Set(
    conversationItems
      .filter((item) => item.isAgent && item.agentRun)
      .map((item) => item.agentRun as string)
  );

  const runsToHydrate = runs
    .map((run) => ({ run, status: normalizeRunStatus(run.status) }))
    .filter((entry): entry is { run: PendingConversationRun; status: PendingRunStatus } => entry.status !== null)
    .filter(({ run }) => !completedAssistantRunIds.has(run.name))
    .filter(({ run }) => !run.prompt?.startsWith('[SILENT_TRIGGER]'))
    .sort((a, b) => {
      const seqA = a.run.sequence ?? 0;
      const seqB = b.run.sequence ?? 0;
      if (seqA !== seqB) return seqA - seqB;
      return a.run.name.localeCompare(b.run.name);
    });

  if (runsToHydrate.length === 0) {
    return prev;
  }

  let result = [...prev];
  const existingKeys = new Set(prev.map((msg) => msg.key));

  for (const { run, status } of runsToHydrate) {
    const prompt = run.prompt?.trim();
    if (prompt && !hasPersistedUserForRun(run, conversationItems, result)) {
      const userKey = `pending-user-${run.name}`;
      if (!existingKeys.has(userKey)) {
        result.push({
          key: userKey,
          from: 'user',
          agentRunId: run.name,
          versions: [{ id: userKey, content: prompt }],
        });
        existingKeys.add(userKey);
      }
    }

    if (!existingKeys.has(run.name)) {
      result.push({
        key: run.name,
        from: 'assistant',
        runStatus: status,
        agentRunId: run.name,
        versions: [{ id: run.name, content: '' }],
      });
      existingKeys.add(run.name);
    } else {
      result = result.map((msg) =>
        msg.key === run.name && PENDING_RUN_STATUSES.has(msg.runStatus)
          ? { ...msg, runStatus: status }
          : msg
      );
    }
  }

  return result;
}

/**
 * Collapse consecutive "tool-only" messages (persisted as one Agent Message
 * per tool call, kind "Tool Result") that share an agent_run_id into a
 * single message with a combined `tools[]` array — matching how the live
 * socket path already accumulates a run's tool calls onto one message (see
 * upsertToolUpdateFromSocket above). Without this, reloading a conversation
 * from history renders one bubble per tool call instead of one per run.
 */
function mergeToolCallGroups(messages: MessageType[]): MessageType[] {
  const grouped: MessageType[] = [];
  const groupIndexByRun = new Map<string, number>();

  for (const msg of messages) {
    // A persisted "Tool Result" message's `content` field holds a narrative
    // description of the call ("Requesting Tool: X\n...\n**Tool Result:**\n
    // {...}"), not an empty string — checking for empty content here always
    // evaluated false, so this whole grouping branch silently never ran.
    // `kind` is the reliable signal: only genuine "Tool Result" records
    // should collapse together, never a real assistant "Message" that
    // happens to carry temp `tools[]` state.
    const isToolOnly = !!msg.tools?.length && msg.kind === 'Tool Result';

    if (isToolOnly) {
      // Prefer grouping by agent_run_id when the backend provided one, but
      // fall back to merging with the immediately preceding tool-only
      // message when it's absent — otherwise every tool call persisted
      // without a run id renders as its own bubble (see the "many single
      // frappe_get_record rows" bug report).
      const previous = grouped[grouped.length - 1];
      const fallbackMergeable = !msg.agentRunId && previous &&
        !!previous.tools?.length &&
        previous.kind === 'Tool Result' &&
        !previous.agentRunId;

      const existingIndex = msg.agentRunId
        ? groupIndexByRun.get(msg.agentRunId)
        : fallbackMergeable
          ? grouped.length - 1
          : undefined;

      if (existingIndex !== undefined) {
        const existing = grouped[existingIndex];
        const toolMap = new Map((existing.tools || []).map((t) => [t.tool_call_id, t]));
        msg.tools!.forEach((t) => toolMap.set(t.tool_call_id, t));
        grouped[existingIndex] = { ...existing, tools: Array.from(toolMap.values()) };
        continue;
      }
      if (msg.agentRunId) groupIndexByRun.set(msg.agentRunId, grouped.length);
    }

    grouped.push(msg);
  }

  return grouped;
}

/**
 * A multi-file send persists one user message per file; the extra files carry
 * no text of their own (content is "📎 <name>"). Fold them into the first
 * bubble so one send renders one user message with all its attachments.
 */
export function collapseAttachmentMessages(messages: MessageType[]): MessageType[] {
  const out: MessageType[] = [];
  for (const msg of messages) {
    const prev = out[out.length - 1];
    const isFileOnly =
      msg.from === 'user' &&
      !!msg.attachment &&
      msg.versions[0]?.content?.trim() === `📎 ${msg.attachment.name}`;
    if (isFileOnly && prev && prev.from === 'user' && prev.attachment && !prev.voiceMessage && prev.kind !== 'Audio') {
      out[out.length - 1] = {
        ...prev,
        moreAttachments: [...(prev.moreAttachments ?? []), msg.attachment!],
      };
      continue;
    }
    out.push(msg);
  }
  return out;
}

/**
 * Attachment chip/thumbnail for a persisted user message. The server File row
 * wins for the URL; the optimistic bubble's local preview is kept as a
 * fallback and while the server row has not been linked yet.
 */
export function resolveMessageAttachment(
  item: ChatMessage,
  prev: MessageType[],
): MessageType['attachment'] {
  if (item.isAgent) return undefined;
  const content = item.content?.trim();
  const optimistic = prev.find(
    (msg) =>
      msg.from === 'user' &&
      msg.attachment &&
      msg.key.startsWith('user-') &&
      msg.versions[0]?.content?.trim() === content,
  )?.attachment;
  if (!item.attachment) return optimistic;
  const info = getFileTypeInfo(item.attachment.name);
  return {
    name: item.attachment.name,
    label: optimistic?.label ?? info.label,
    previewUrl: info.isImage ? item.attachment.url : undefined,
  };
}

/**
 * A `Tool Call` request row is superseded by the `Tool Result` row of the same
 * call (same run and tool, one-to-one, result later in the list); keep only
 * the call rows that are still waiting for a result.
 */
export function dropSupersededToolCalls(items: ChatMessage[]): ChatMessage[] {
  const results = new Map<string, number>();
  for (const item of items) {
    if (item.kind === 'Tool Result' && item.toolName) {
      const k = `${item.agentRun ?? ''}|${item.toolName}`;
      results.set(k, (results.get(k) ?? 0) + 1);
    }
  }
  if (results.size === 0) return items;
  return items.filter((item) => {
    if (item.kind !== 'Tool Call' || !item.toolName) return true;
    const k = `${item.agentRun ?? ''}|${item.toolName}`;
    const left = results.get(k) ?? 0;
    if (left <= 0) return true;
    results.set(k, left - 1);
    return false;
  });
}

/**
 * The live message of a run (keyed by the run id, carrying its tool rows and
 * streamed answer) is kept across history merges for its tool state. Once the
 * persisted answer for the same run is in history (e.g. after an approval
 * decision refreshes history before the realtime message lands), keeping the
 * live copy renders the final answer twice. Drop the live copy when its tools
 * are already persisted, otherwise keep the tools without the duplicate text.
 */
export function reconcileLiveRunWithHistory(
  msg: MessageType,
  items: ChatMessage[],
): MessageType | null {
  if (msg.from !== 'assistant' || !msg.tools?.length || !msg.agentRunId) return msg;
  const runItems = items.filter((item) => item.agentRun === msg.agentRunId && item.isAgent);
  const answer = runItems.find((item) => item.kind === 'Message' && item.content?.trim());
  if (!answer) return msg;
  const persistedTools = new Set(
    runItems.filter((item) => item.kind === 'Tool Result' && item.toolName).map((item) => item.toolName),
  );
  if (msg.tools.every((tool) => persistedTools.has(tool.name))) return null;
  return { ...msg, versions: msg.versions.map((v) => ({ ...v, content: '' })) };
}

export function mergeConversationItemsIntoMessages(
  prev: MessageType[],
  conversationItems: ChatMessage[],
  preserveDuringTransition: boolean = false
): MessageType[] {
  // During transition, if API returns empty, preserve all existing messages
  if (preserveDuringTransition && conversationItems.length === 0) {
    return prev;
  }

  // If we have no items to merge, return previous messages (preserve state)
  if (conversationItems.length === 0) {
    return prev;
  }

  // The live-streamed bubble is keyed by the run id and carries the tools; the persisted assistant message
  // for that run has its own id. When both hold the same text the persisted one must take over the bubble's
  // tools, otherwise the tool-bearing temp bubble is kept next to it and the reply shows twice.
  const adoptedRunBubbles = new Set<string>();
  const runBubbleFor = (item: ChatMessage): MessageType | undefined => {
    if (!item.isAgent || !item.agentRun || item.kind === 'Tool Result') return undefined;
    const bubble = prev.find((msg) => msg.key === item.agentRun && msg.from === 'assistant');
    if (!bubble || adoptedRunBubbles.has(bubble.key)) return undefined;
    if (messageContent(bubble).trim() !== (item.content ?? '').trim()) return undefined;
    return bubble;
  };

  const persistedToolNames = (runId: string | undefined): Set<string | undefined> =>
    new Set(
      conversationItems
        .filter((it) => it.isAgent && it.agentRun === runId && it.kind === 'Tool Result' && it.toolName)
        .map((it) => it.toolName),
    );

  const mapped: MessageType[] = dropSupersededToolCalls(conversationItems).map((item) => {
    const runBubble = prev.some((msg) => msg.key === item.id) ? undefined : runBubbleFor(item);
    if (runBubble) adoptedRunBubbles.add(runBubble.key);
    const tempMessage = prev.find((msg) => msg.key === item.id) ?? runBubble;
    const tempTools = tempMessage?.tools || [];

    const baseMessage: MessageType = {
      key: item.id,
      from: item.isAgent ? 'assistant' : 'user',
      agentRunId: item.agentRun,
      kind: item.kind,
      createdAt: item.createdAt,
      toolCallId: item.toolCallId,
      generatedImage: item.generatedImage,
      generatedAudio: item.generatedAudio,
      generatedVideo: item.generatedVideo,
      voiceMessage: item.voiceMessage,
      sttModel: item.sttModel,
      status: item.status,
      attachments: item.attachments?.length
        ? item.attachments.map((a) => ({
            name: a.name,
            label: a.isImage ? 'Image' : 'File',
            previewUrl: a.isImage ? a.url : undefined,
          }))
        : tempMessage?.attachments,
      injected_memories: item.injectedMemories,
      attachment: tempMessage?.attachment ?? resolveMessageAttachment(item, prev),
      // Reasoning/thinking text is streamed client-side only (not persisted
      // server-side), so it must be carried over from the prior local
      // message the same way tools are, or it vanishes the moment the
      // conversation is re-synced from the server after the run completes.
      reasoning: tempMessage?.reasoning ?? consumeReasoningCache(item.id),
      reasoningStreaming: tempMessage?.reasoningStreaming,
      versions: [
        {
          id: item.id,
          content: item.content,
        },
      ],
    };

    if ((item.kind === 'Tool Result' || item.kind === 'Tool Call') && item.toolName) {
      // A persisted `Tool Call` (request, status Started/Queued) has no result
      // yet. Render it through the same tool row as a result so it shows the
      // running state instead of the raw "Requesting Tool: ..." narrative.
      baseMessage.kind = 'Tool Result';
      const parsedArgs = safeParseJsonRecord(item.toolArgs);

      const tempTool = tempTools.find((tool) => tool.name === item.toolName);
      const tool_call_id = item.toolCallId || tempTool?.tool_call_id || `temp-${item.id}-${item.toolName}`;

      const apiTool = {
        tool_call_id,
        name: item.toolName,
        description: item.toolName,
        status: mapToolStatusToState(item.toolStatus) as NonNullable<MessageType['tools']>[number]['status'],
        parameters: parsedArgs,
        result: item.toolStatus === 'Completed' ? extractToolPayload(item.content) : undefined,
        error: item.toolStatus === 'Failed' ? extractToolPayload(item.content) : undefined,
      };

      const toolMap = new Map<string, typeof apiTool>();
      tempTools.forEach((tool) => {
        // The live tool row can have lost its arguments ({}); the stored tool
        // call row is authoritative for them.
        const needsArgs =
          tool.tool_call_id === tool_call_id && !hasKeys(tool.parameters) && hasKeys(parsedArgs);
        toolMap.set(tool.tool_call_id, needsArgs ? { ...tool, parameters: parsedArgs } : tool);
      });

      if (!toolMap.has(tool_call_id)) toolMap.set(tool_call_id, apiTool);

      baseMessage.tools = Array.from(toolMap.values());
    } else if (tempTools.length > 0) {
      // An adopted live bubble hands over only the tools that have no persisted row of their own,
      // otherwise the same call shows once as its Tool Result row and again under the answer.
      const ownTools = runBubble
        ? tempTools.filter((tool) => !persistedToolNames(item.agentRun).has(tool.name))
        : tempTools;
      if (ownTools.length > 0) baseMessage.tools = ownTools;
    }

    return baseMessage;
  });

  const apiMessageIds = new Set(conversationItems.map((item) => item.id));

  const shouldPreserveTempMessage = (msg: MessageType): boolean => {
    if (apiMessageIds.has(msg.key)) return false;
    if (adoptedRunBubbles.has(msg.key)) return false;
    if (isPendingRunMessage(msg)) return true;
    if (msg.tools && msg.tools.length > 0) return true;

    const runId = msg.agentRunId ?? (isHydratedUserMessageKey(msg.key)
      ? msg.key.slice('pending-user-'.length)
      : undefined);
    const content = messageContent(msg);

    if (runId || isHydratedUserMessageKey(msg.key)) {
      const userPersisted = conversationItems.some(
        (item) =>
          !item.isAgent &&
          (item.agentRun === runId ||
            (content.length > 0 && item.content?.trim() === content))
      );
      if (!userPersisted) return true;
    }

    return false;
  };

  // During transition, preserve all messages not in API response
  // Otherwise, preserve pending runs, linked user bubbles, and tool UI state
  const remainingTempMessages = (preserveDuringTransition
    ? prev.filter((msg) => !apiMessageIds.has(msg.key) && !adoptedRunBubbles.has(msg.key))
    : prev.filter(shouldPreserveTempMessage)
  ).flatMap((msg) => {
    const reconciled = reconcileLiveRunWithHistory(msg, conversationItems);
    return reconciled ? [reconciled] : [];
  });

  return reconcileLiveTools(mergeToolCallGroups(collapseAttachmentMessages(mapped)), remainingTempMessages, isPendingRunMessage, messageContent);
}
