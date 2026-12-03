import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import type {
  Automation,
  AutomationTrigger,
  AutomationTriggerAttachment,
  AutomationTriggerSummary,
  DeleteAutomationResponse,
  DeleteTriggerResponse,
  RunAutomationNowResponse,
  ScheduledAutomationSummary,
} from '@/types/automation.types';

// ---------------------------------------------------------------------------
// Automation CRUD / lifecycle
// ---------------------------------------------------------------------------

export interface ListAutomationsParams {
  agent?: string;
  status?: string;
}

/**
 * List Automations visible to the current user.
 */
export async function listAutomations(params: ListAutomationsParams = {}): Promise<Automation[]> {
  try {
    const result = await call.get('huf.ai.automation.api.list_automations', {
      agent: params.agent ?? undefined,
      status: params.status ?? undefined,
    });
    return (result?.message ?? result) as Automation[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching automations');
    return [];
  }
}

/**
 * Get a single Automation.
 */
export async function getAutomation(automation: string): Promise<Automation | undefined> {
  try {
    const result = await call.get('huf.ai.automation.api.get_automation', { automation });
    return (result?.message ?? result) as Automation;
  } catch (error) {
    handleFrappeError(error, 'Error fetching automation');
  }
}

export interface ConversationDraftMessage {
  role: string;
  content: string;
}

export interface ConversationAutomationDraft {
  conversation: string;
  agent: string;
  title?: string;
  messages: ConversationDraftMessage[];
}

/**
 * Best-effort automation draft sourced from an existing Agent Conversation
 * -- backs the chat header's "Create automation from this chat" action.
 * Does not call an LLM; just returns the conversation's Agent and its plain
 * messages so the Automation form can pre-fill the Agent and let the user
 * write the Task Instruction themselves.
 */
export async function draftAutomationFromConversation(
  conversationName: string
): Promise<ConversationAutomationDraft | undefined> {
  try {
    const result = await call.post('huf.ai.automation.api.draft_automation_from_conversation', {
      conversation_name: conversationName,
    });
    return (result?.message ?? result) as ConversationAutomationDraft;
  } catch (error) {
    handleFrappeError(error, 'Error drafting automation from conversation');
  }
}

export interface CreateAutomationParams {
  automation_name: string;
  agent?: string;
  instruction?: string;
  description?: string;
  project?: string;
  model_override?: string;
  run_as_user?: string;
  input_template?: string;
  conversation_mode?: string;
  conversation?: string;
  notify_user?: 0 | 1;
  source_system?: string;
  metadata?: string | Record<string, unknown>;
  action_type?: string;
  decision_policy?: string;
  decision_state_template?: string;
  decision_output_field?: string;
  decision_output_map?: string | Record<string, string>;
  decision_on_failure?: string;
  decision_fallback_value?: string;
}

/**
 * Create a new Automation (always starts in Draft status).
 */
export async function createAutomation(params: CreateAutomationParams): Promise<Automation> {
  try {
    const result = await call.post('huf.ai.automation.api.create_automation', {
      automation_name: params.automation_name,
      agent: params.agent ?? undefined,
      instruction: params.instruction ?? undefined,
      description: params.description ?? undefined,
      project: params.project ?? undefined,
      model_override: params.model_override ?? undefined,
      run_as_user: params.run_as_user ?? undefined,
      input_template: params.input_template ?? undefined,
      conversation_mode: params.conversation_mode ?? undefined,
      conversation: params.conversation ?? undefined,
      notify_user: params.notify_user ?? undefined,
      source_system: params.source_system ?? undefined,
      metadata: params.metadata ?? undefined,
      action_type: params.action_type ?? undefined,
      decision_policy: params.decision_policy ?? undefined,
      decision_state_template: params.decision_state_template ?? undefined,
      decision_output_field: params.decision_output_field ?? undefined,
      decision_output_map: params.decision_output_map ?? undefined,
      decision_on_failure: params.decision_on_failure ?? undefined,
      decision_fallback_value: params.decision_fallback_value ?? undefined,
    });
    return (result?.message ?? result) as Automation;
  } catch (error) {
    handleFrappeError(error, 'Error creating automation');
    throw error;
  }
}

export interface UpdateAutomationParams {
  automation: string;
  automation_name?: string;
  description?: string;
  status?: string;
  disabled?: 0 | 1;
  agent?: string;
  model_override?: string;
  project?: string;
  run_as_user?: string;
  instruction?: string;
  input_template?: string;
  conversation_mode?: string;
  conversation?: string;
  notify_user?: 0 | 1;
  source_system?: string;
  metadata?: string | Record<string, unknown>;
  action_type?: string;
  decision_policy?: string;
  decision_state_template?: string;
  decision_output_field?: string;
  decision_output_map?: string | Record<string, string>;
  decision_on_failure?: string;
  decision_fallback_value?: string;
}

/**
 * Update an existing Automation. Only known, explicit fields are accepted
 * server-side (see huf.ai.automation.service._UPDATABLE_FIELDS).
 */
export async function updateAutomation(params: UpdateAutomationParams): Promise<Automation> {
  try {
    const { automation, ...fields } = params;
    // Filter out undefined values
    const payload = Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== undefined));
    const result = await call.post('huf.ai.automation.api.update_automation', {
      automation,
      ...payload,
    });
    return (result?.message ?? result) as Automation;
  } catch (error) {
    handleFrappeError(error, 'Error updating automation');
    throw error;
  }
}

/**
 * Archive an Automation (status transition, not a destructive delete).
 */
export async function archiveAutomation(automation: string): Promise<Automation> {
  try {
    const result = await call.post('huf.ai.automation.api.archive_automation', { automation });
    return (result?.message ?? result) as Automation;
  } catch (error) {
    handleFrappeError(error, 'Error archiving automation');
    throw error;
  }
}

/**
 * Permanently delete an Automation. Only allowed while Draft or Archived.
 */
export async function deleteAutomation(automation: string): Promise<DeleteAutomationResponse> {
  try {
    const result = await call.post('huf.ai.automation.api.delete_automation', { automation });
    return (result?.message ?? result) as DeleteAutomationResponse;
  } catch (error) {
    handleFrappeError(error, 'Error deleting automation');
    return { success: false };
  }
}

/**
 * Run an Automation immediately (bypassing any trigger/schedule).
 */
export async function runAutomationNow(automation: string): Promise<RunAutomationNowResponse> {
  try {
    const result = await call.post('huf.ai.automation.api.run_automation_now', { automation });
    return (result?.message ?? result) as RunAutomationNowResponse;
  } catch (error) {
    handleFrappeError(error, 'Error running automation');
    throw error;
  }
}

/**
 * Pause an Automation (status -> Paused).
 */
export async function pauseAutomation(automation: string): Promise<Automation> {
  try {
    const result = await call.post('huf.ai.automation.api.pause_automation', { automation });
    return (result?.message ?? result) as Automation;
  } catch (error) {
    handleFrappeError(error, 'Error pausing automation');
    throw error;
  }
}

/**
 * Resume a paused (or draft/error) Automation (status -> Active).
 */
export async function resumeAutomation(automation: string): Promise<Automation> {
  try {
    const result = await call.post('huf.ai.automation.api.resume_automation', { automation });
    return (result?.message ?? result) as Automation;
  } catch (error) {
    handleFrappeError(error, 'Error resuming automation');
    throw error;
  }
}

// ---------------------------------------------------------------------------
// Automation Trigger CRUD
// ---------------------------------------------------------------------------

/**
 * List Automation Trigger rows for an Automation.
 */
export async function listTriggers(automation: string): Promise<AutomationTriggerSummary[]> {
  try {
    const result = await call.get('huf.ai.automation.api.list_triggers', { automation });
    return (result?.message ?? result) as AutomationTriggerSummary[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching triggers');
    return [];
  }
}

export interface CreateTriggerParams {
  automation: string;
  trigger_type: string;
  trigger_name?: string;
  disabled?: 0 | 1;
  // Schedule
  schedule_type?: string;
  cron_expression?: string;
  run_at?: string;
  scheduled_interval?: string;
  timezone?: string;
  start_at?: string;
  end_at?: string;
  misfire_policy?: string;
  interval_count?: number;
  execution_mode?: string;
  // Doc Event
  reference_doctype?: string;
  doc_event?: string;
  prompt_field?: string;
  prompt_field_mode?: string;
  condition?: string;
  // Doc Event child table. NOTE: as of this writing,
  // huf.ai.automation.api's `_TRIGGER_FIELDS` (both create_trigger and
  // update_trigger use it) does not include `file_attachments`, so this
  // value is silently dropped server-side today -- included here so the
  // client contract is correct once that backend gap is closed. Flagged
  // for a follow-up backend fix; out of scope for this frontend task.
  file_attachments?: AutomationTriggerAttachment[];
  // Webhook
  webhook_slug?: string;
  webhook_key?: string;
  allowed_methods?: string;
  auth_mode?: string;
  signature_header?: string;
  secret?: string;
  response_mode?: string;
  // App Event
  app_name?: string;
  event_name?: string;
  event_source?: string;
  payload_mapping?: string;
  // Shared
  source_system?: string;
  metadata?: string | Record<string, unknown>;
  disabled_reason?: string;
}

/**
 * Create an Automation Trigger for an Automation.
 */
export async function createTrigger(params: CreateTriggerParams): Promise<AutomationTrigger> {
  try {
    const { automation, trigger_type, ...fields } = params;
    const result = await call.post('huf.ai.automation.api.create_trigger', {
      automation,
      trigger_type,
      ...fields,
    });
    return (result?.message ?? result) as AutomationTrigger;
  } catch (error) {
    handleFrappeError(error, 'Error creating trigger');
    throw error;
  }
}

export interface UpdateTriggerParams extends Omit<CreateTriggerParams, 'automation' | 'trigger_type'> {
  trigger: string;
}

/**
 * Update an existing Automation Trigger. `automation` cannot be reassigned
 * through this endpoint (matches huf.ai.automation.api.update_trigger).
 */
export async function updateTrigger(params: UpdateTriggerParams): Promise<AutomationTrigger> {
  try {
    const { trigger, ...fields } = params;
    const result = await call.post('huf.ai.automation.api.update_trigger', {
      trigger,
      ...fields,
    });
    return (result?.message ?? result) as AutomationTrigger;
  } catch (error) {
    handleFrappeError(error, 'Error updating trigger');
    throw error;
  }
}

/**
 * Delete an Automation Trigger.
 */
export async function deleteTrigger(trigger: string): Promise<DeleteTriggerResponse> {
  try {
    const result = await call.post('huf.ai.automation.api.delete_trigger', { trigger });
    return (result?.message ?? result) as DeleteTriggerResponse;
  } catch (error) {
    handleFrappeError(error, 'Error deleting trigger');
    return { success: false };
  }
}

/**
 * List Automations that have at least one enabled Schedule-type
 * Automation Trigger.
 */
export async function listScheduledAutomations(): Promise<ScheduledAutomationSummary[]> {
  try {
    const result = await call.get('huf.ai.automation.api.list_scheduled_automations');
    return (result?.message ?? result) as ScheduledAutomationSummary[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching scheduled automations');
    return [];
  }
}

export interface AutomationRuntimeModeResponse {
  mode: 'new' | 'legacy';
}

/**
 * Get the current automation trigger runtime mode.
 * Returns 'new' (default) or 'legacy' if the site is in legacy mode.
 */
export async function getAutomationRuntimeMode(): Promise<AutomationRuntimeModeResponse> {
  try {
    const result = await call.get('huf.ai.automation.api.get_automation_runtime_mode');
    return (result?.message ?? result) as AutomationRuntimeModeResponse;
  } catch (error) {
    handleFrappeError(error, 'Error fetching automation runtime mode');
    return { mode: 'new' };
  }
}

// ---------------------------------------------------------------------------
// Event Aliases (named business events for the App Event trigger)
// ---------------------------------------------------------------------------

export interface EventAliasSummary {
  name: string;
  app: string;
  key: string;
  label: string;
  description?: string;
  status: 'Active' | 'Deprecated';
  replaced_by?: string;
}

/**
 * List Event Aliases the current user can read, ordered by app then label.
 * Returns an empty list when none exist. Rejects when the request fails (for
 * example no read permission) so callers can tell "none yet" from "could not load".
 */
export async function listEventAliases(): Promise<EventAliasSummary[]> {
  const result = await call.get('huf.api.events.list_aliases', {});
  return (result?.message ?? result ?? []) as EventAliasSummary[];
}
