import type { ToolUIPart } from 'ai';

export type MessageType = {
  key: string;
  from: 'user' | 'assistant';
  versions: {
    id: string;
    content: string;
  }[];
  kind?: string;
  /** When the persisted message was created (Frappe datetime), shown in the action row. */
  createdAt?: string;
  /** The model's call id this persisted row answers (set on rows like a `confirmation_result` follow-up). */
  toolCallId?: string;
  generatedImage?: string;
  generatedAudio?: string;
  generatedVideo?: string;
  voiceMessage?: string;
  runStatus?: 'Queued' | 'Started' | 'Success' | 'Failed' | 'Waiting Authentication';
  /** Links a user bubble to the Agent Run that created it (for merge/hydration). */
  agentRunId?: string;
  /** Subscription Runtime this run is parked on while `runStatus` is
   * `'Waiting Authentication'` — the auth-challenge API is keyed by runtime
   * name, so `SubscriptionAuthCard` needs this to resume/poll/cancel. */
  runtimeName?: string;
  /** Stop was pressed and the server has not yet reported the run as ended. */
  stopping?: boolean;
  error?: string;
  sttModel?: string;
  status?: string;
  /** Every file attached to this user message (thumbnails for images). */
  attachments?: {
    name: string;
    label: string;
    previewUrl?: string;
  }[];
  attachment?: {
    name: string;
    label: string;
    previewUrl?: string;
  };
  /** Further files sent in the same turn (one bubble, all attachments). */
  moreAttachments?: {
    name: string;
    label: string;
    previewUrl?: string;
  }[];
  tools?: {
    tool_call_id: string;
    name: string;
    description: string;
    status: ToolUIPart['state'] | 'output-cancelled';
    parameters: Record<string, unknown>;
    result: string | undefined;
    error: string | undefined;
    /** Client-side wall-clock timestamp (ms) captured when the tool first entered a running state. Frontend-only approximation, not exact server timing. */
    startedAt?: number;
    /** Elapsed ms between startedAt and the tool reaching a terminal (output-available/output-error) state. */
    durationMs?: number;
    /**
     * `Agent Procedure Run` this call belongs to, when it was executed as
     * part of a deterministic procedure rather than a direct model tool
     * call. Tool calls in the same message that share this id collapse
     * into one `ProcedureRunRow` per D8 instead of rendering N rows.
     */
    agentProcedureRun?: string;
  }[];
  injected_memories?: string[];
  /** Provider thinking/reasoning text, shown collapsed above the answer. */
  reasoning?: string;
  reasoningStreaming?: boolean;
};
