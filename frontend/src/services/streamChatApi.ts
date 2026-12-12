/**
 * SSE streaming API for agent chat.
 * Provides real-time streaming with REST fallback.
 */

import {
  newConversation,
  sendMessageToConversation,
  type NewConversationResponse,
  type SendMessageResponse,
} from './chatApi';
import { newStreamClientKey, setStreamRunId } from '@/components/chat/composer/activeRun';
import {
  GATEWAY_STATUSES,
  GatewayError,
  recoverRunAfterGateway,
} from '@/components/chat/composer/gatewayRecovery';

const frappeUrl = import.meta.env.VITE_FRAPPE_URL || window.location.origin;

/** Module-level flag: set once at app load, read by ChatInput */
export let streamingAvailable = false;

export function setStreamingAvailable(value: boolean): void {
  streamingAvailable = value;
}

export interface StreamChunk {
  type: 'delta' | 'reasoning' | 'tool_call' | 'complete' | 'error' | 'run_started' | 'decision.trace';
  content?: string;
  full_response?: string;
  full_reasoning?: string;
  reasoning_content?: string;
  response?: string;
  conversation_id?: string;
  success?: boolean;
  agent_run_id?: string;
  agent_message_id?: string;
  session_id?: string;
  provider?: string;
  error?: string;
  /** Payload of a `decision.trace` chunk (server key `decision_trace`; `trace` accepted too). */
  decision_trace?: unknown;
  trace?: unknown;
  tool_call?: { id?: string; function?: { name?: string; arguments?: unknown } };
  /** Set on a synthesized error chunk when the gateway answered 502/503/504. */
  gateway_status?: number;
  /** Set on a recovered result when the run was still open after the recovery deadline. */
  queued?: boolean;
}

type FrappeWindow = Window & {
  csrf_token?: string;
};

function getCsrfToken(): string {
  return (window as FrappeWindow).csrf_token || '';
}

/**
 * True for a fetch/stream rejection caused by an AbortController we fired
 * ourselves (user-initiated stop), as opposed to a real network/server
 * failure. Browsers throw a DOMException named "AbortError"; some fetch
 * polyfills throw a plain Error with the same name, so check by name only.
 */
function isAbortError(err: unknown): boolean {
  return typeof err === 'object' && err !== null && 'name' in err && (err as { name?: unknown }).name === 'AbortError';
}

/**
 * Check if streaming endpoint is available. Call once at app load.
 */
export async function checkStreamingAvailable(): Promise<boolean> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 3000);

  try {
    const res = await fetch(`${frappeUrl}/huf/stream/ping`, {
      method: 'GET',
      credentials: 'include',
      signal: controller.signal,
    });
    clearTimeout(timeout);
    if (res.ok) {
      const data = await res.json();
      return data?.ok === true || data?.status === 'ok';
    }
    return false;
  } catch {
    clearTimeout(timeout);
    return false;
  }
}

/**
 * Re-probe the stream endpoint after a failed send. A single failed request
 * (validation, permission, model error, dropped connection) says nothing about
 * whether SSE works, so streaming is only switched off when the ping itself
 * fails. Never throws.
 */
export async function refreshStreamingAvailability(): Promise<boolean> {
  const ok = await checkStreamingAvailable();
  streamingAvailable = ok;
  return ok;
}

export interface StreamAgentFile {
  file_id: string;
  file_url: string;
  filename: string;
  is_image: number;
}

export interface StreamAgentParams {
  agentName: string;
  message: string;
  conversationId?: string;
  skipUserMessage?: boolean;
  /** Re-run the conversation's last user message; the server stores no new user message. */
  regenerate?: boolean;
  files?: StreamAgentFile[];
  modelOverride?: string;
  /** HUF Project to associate a newly created conversation with, if any. */
  project?: string;
  /**
   * User-triggered cancellation signal (e.g. a "Stop" button), distinct from
   * the internal 3s connectivity guard used elsewhere in this module.
   */
  signal?: AbortSignal;
  /** Sent as `client_idempotency_key`, so the run can be found if the response is lost. */
  clientKey?: string;
  /** `false` creates the new conversation with tools off (ignored for existing conversations). */
  toolsEnabled?: boolean;
}

/**
 * Stream agent response via SSE. Yields chunks and returns final result.
 */
export async function* streamAgentResponse(
  params: StreamAgentParams
): AsyncGenerator<StreamChunk, StreamChunk | undefined, unknown> {
  const { agentName, message, conversationId, skipUserMessage, regenerate, files, modelOverride, project, signal, clientKey, toolsEnabled } = params;
  const url = `${frappeUrl}/huf/stream/${encodeURIComponent(agentName)}`;

  const body: Record<string, unknown> = {
    prompt: message,
    channel_id: 'Chat',
  };
  if (conversationId) {
    body.conversation_id = conversationId;
  } else {
    body.create_new = true;
  }
  if (skipUserMessage) {
    body.skip_user_message = true;
  }
  if (regenerate && conversationId) {
    body.regenerate = true;
  }
  if (files?.length) {
    body.files = files;
  }
  if (modelOverride) {
    body.model_override = modelOverride;
  }
  if (project) {
    body.project = project;
  }
  // Honoured by the server only when it creates the conversation.
  if (toolsEnabled === false && !conversationId) {
    body.tools_enabled = 0;
  }
  if (clientKey) {
    body.client_idempotency_key = clientKey;
  }

  const res = await fetch(url, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-Frappe-CSRF-Token': getCsrfToken(),
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok) {
    yield {
      type: 'error',
      error: `Request failed: ${res.status}`,
      gateway_status: GATEWAY_STATUSES.has(res.status) ? res.status : undefined,
    };
    return;
  }

  const reader = res.body?.getReader();
  if (!reader) {
    yield { type: 'error', error: 'No response body' };
    return;
  }

  const decoder = new TextDecoder();
  let buffer = '';

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n\n');
      buffer = lines.pop() ?? '';

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          const data = JSON.parse(line.slice(6)) as StreamChunk;
          yield data;
          if (data.type === 'complete' || data.type === 'error') {
            return data;
          }
        } catch {
          // Skip malformed lines
        }
      }
    }
  } finally {
    reader.releaseLock();
  }

  return undefined;
}

export type ChatResult = NewConversationResponse | SendMessageResponse;

export interface SendMessageOptions {
  useStreaming: boolean;
  onDelta?: (text: string) => void;
  onReasoningDelta?: (text: string) => void;
  /** A tool was announced (it runs next); `onToolsSettled` fires when the model moves on or completes. */
  onToolCall?: (call: NonNullable<StreamChunk['tool_call']>) => void;
  onToolsSettled?: () => void;
  /** A decide tool produced its decision trace (stream chunk `decision.trace`). */
  onDecisionTrace?: (trace: unknown) => void;
  /** The run exists on the server (first stream frame): its id and conversation id are known. */
  onRunStarted?: (info: { runId?: string; conversationId?: string }) => void;
  skipUserMessage?: boolean;
  files?: StreamAgentFile[];
  /** User-triggered cancellation signal for the streaming path (SSE only). */
  signal?: AbortSignal;
}

/**
 * A failed first send in a new chat: the server may already have created the
 * conversation. Carry its id on the error so the UI adopts it instead of
 * leaving the URL on /chat/new (which orphans it on the follow-up).
 */
export function withCreatedConversationId<E>(err: E, conversationId?: string): E {
  if (conversationId && err && typeof err === 'object') {
    (err as { conversationId?: string }).conversationId = conversationId;
  }
  return err;
}

export function createdConversationIdOf(err: unknown): string | undefined {
  const id = err && typeof err === 'object' ? (err as { conversationId?: unknown }).conversationId : undefined;
  return typeof id === 'string' && id ? id : undefined;
}

/**
 * Unified sendMessage: same response shape for SSE and REST.
 */
export async function sendMessage(
  params: {
    agent: string;
    message: string;
    conversationId?: string;
    skipUserMessage?: boolean;
    /** Re-run the conversation's last user message (existing conversations only). */
    regenerate?: boolean;
    files?: StreamAgentFile[];
    modelOverride?: string;
    /** HUF Project to associate a newly created conversation with, if any. */
    project?: string;
    /** Per-conversation tools switch; `false` creates/keeps the conversation with tools off. */
    toolsEnabled?: boolean;
  },
  options: SendMessageOptions
): Promise<ChatResult> {
  const { useStreaming, onDelta, onReasoningDelta, onToolCall, onToolsSettled, onDecisionTrace, onRunStarted, skipUserMessage, files, signal } = options;
  const streamSkip = params.skipUserMessage ?? skipUserMessage;
  const streamFiles = params.files ?? files;

  if (useStreaming) {
    let lastComplete: StreamChunk | undefined;
    // Tracks the latest partial text so a user-initiated stop can still
    // return a well-formed "complete" result with whatever arrived so far,
    // instead of losing it or surfacing as an error.
    let lastPartialResponse = '';
    let lastPartialReasoning: string | undefined;
    let runId: string | null = null;
    // The server announces the conversation in `run_started`. Keep it so a stop
    // (or a dropped body) on the first message of a new chat still returns the
    // conversation id instead of losing the conversation.
    let streamConversationId: string | undefined = params.conversationId;
    const startedAt = Date.now();
    setStreamRunId(null);
    const clientKey = newStreamClientKey();
    try {
      for await (const chunk of streamAgentResponse({
        agentName: params.agent,
        message: params.message,
        conversationId: params.conversationId,
        skipUserMessage: streamSkip,
        regenerate: params.regenerate,
        files: streamFiles,
        modelOverride: params.modelOverride,
        project: params.project,
        toolsEnabled: params.toolsEnabled,
        signal,
        clientKey,
      })) {
        if (chunk.type === 'run_started') {
          runId = chunk.agent_run_id ?? null;
          streamConversationId = chunk.conversation_id ?? streamConversationId;
          setStreamRunId(runId);
          onRunStarted?.({ runId: runId ?? undefined, conversationId: chunk.conversation_id });
          continue;
        }
        if (chunk.type === 'decision.trace') {
          const trace = chunk.decision_trace ?? chunk.trace;
          if (trace) onDecisionTrace?.(trace);
          continue;
        }
        if (chunk.type === 'tool_call' && chunk.tool_call) onToolCall?.(chunk.tool_call);
        if (chunk.type === 'delta' || chunk.type === 'complete') onToolsSettled?.();
        if (chunk.type === 'delta' && chunk.full_response !== undefined) {
          lastPartialResponse = chunk.full_response;
          onDelta?.(chunk.full_response);
        }
        if (chunk.type === 'reasoning' && chunk.full_reasoning !== undefined) {
          lastPartialReasoning = chunk.full_reasoning;
          onReasoningDelta?.(chunk.full_reasoning);
        }
        if (chunk.type === 'complete') {
          lastComplete = chunk;
          if (onDelta) {
            const final =
              chunk.response ?? chunk.full_response ?? '';
            if (final) onDelta(final);
          }
          break;
        }
        if (chunk.type === 'error') {
          streamConversationId = chunk.conversation_id ?? streamConversationId;
          if (chunk.gateway_status) throw new GatewayError(chunk.gateway_status);
          throw new Error(chunk.error ?? 'Stream error');
        }
      }
    } catch (err) {
      // User-initiated cancellation is a normal outcome, not a failure: keep
      // whatever partial text/reasoning already streamed in and synthesize a
      // successful completion instead of propagating the abort as an error.
      if (isAbortError(err) || signal?.aborted) {
        lastComplete = {
          type: 'complete',
          success: true,
          full_response: lastPartialResponse,
          response: lastPartialResponse,
          full_reasoning: lastPartialReasoning,
          conversation_id: streamConversationId,
          agent_run_id: runId ?? undefined,
        };
      } else if (err instanceof GatewayError || (runId && err instanceof TypeError)) {
        // Gateway timeout (or the body dropped after the run started): the run may still
        // be going. Poll it for a bounded time; the message is never re-sent.
        const recovered = await recoverRunAfterGateway({
          runId,
          conversationId: streamConversationId,
          clientKey,
          startedAt,
          signal,
        }).catch((recoveryError: unknown) => {
          if (isAbortError(recoveryError) || signal?.aborted) return null;
          throw recoveryError;
        });
        lastComplete = recovered
          ? { type: 'complete', ...recovered, conversation_id: recovered.conversation_id ?? streamConversationId }
          : {
              type: 'complete',
              success: true,
              full_response: lastPartialResponse,
              response: lastPartialResponse,
              conversation_id: streamConversationId,
              agent_run_id: runId ?? undefined,
            };
      } else {
        throw withCreatedConversationId(err, params.conversationId ? undefined : streamConversationId);
      }
    } finally {
      setStreamRunId(null);
    }

    if (!lastComplete) {
      throw new Error('Stream ended without complete event');
    }

    const data = lastComplete;
    const runShape = {
      success: data.success ?? true,
      response: data.response ?? data.full_response ?? '',
      error: data.error ?? null,
      conversation_id: data.conversation_id,
      agent_run_id: data.agent_run_id,
      agent_message_id: data.agent_message_id,
      session_id: data.session_id,
      provider: data.provider,
      structured: null as unknown,
    };

    if (params.conversationId) {
      return {
        message: {
          success: runShape.success,
          queued: data.queued ?? false,
          status: data.queued ? 'Queued' : runShape.success ? 'Success' : 'Failed',
          response: runShape.response,
          error: runShape.error ?? undefined,
          conversation_id: data.conversation_id ?? '',
          agent_run_id: data.agent_run_id ?? '',
          agent_message_id: data.agent_message_id ?? '',
          session_id: data.session_id ?? '',
          provider: data.provider ?? '',
          structured: null,
        },
      } as SendMessageResponse;
    }

    return {
      message: {
        success: runShape.success,
        queued: data.queued ?? false,
        status: data.queued ? 'Queued' : runShape.success ? 'Success' : 'Failed',
        conversation_id: data.conversation_id ?? '',
        agent_message_id: data.agent_message_id ?? '',
        run: runShape,
      },
    } as NewConversationResponse;
  }

  if (params.conversationId) {
    return sendMessageToConversation({
      conversation: params.conversationId,
      message: params.message,
      skip_user_message: streamSkip,
      files: streamFiles,
      modelOverride: params.modelOverride,
      regenerate: params.regenerate,
    }) as Promise<SendMessageResponse>;
  }

  return newConversation({
    agent: params.agent,
    message: params.message,
    skip_user_message: streamSkip,
    files: streamFiles,
    modelOverride: params.modelOverride,
    project: params.project,
    tools_enabled: params.toolsEnabled,
  }) as Promise<NewConversationResponse>;
}
