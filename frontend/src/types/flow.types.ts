import { Node as ReactFlowNode, Edge as ReactFlowEdge } from 'reactflow';

export type FlowStatus = 'draft' | 'active' | 'paused' | 'error';

export type NodeType =
  | 'trigger'
  | 'action'
  | 'end';

export type TriggerType =
  | 'webhook'
  | 'schedule'
  | 'doc-event'
  | 'gateway'
  | 'whatsapp'
  | 'telegram'
  | 'app';

/**
 * Value (FIELD_CONTRACT section 2): literal, `{$from}` reference, `{$template, vars}`,
 * or arrays/objects of Values. Kept loose; the schema validates it server-side.
 */
export type FlowValue = unknown;

/** `{ "$from": "<path>" }` reference (foreach.items / foreach.collect accept only this). */
export interface FlowReference {
  $from: string;
}

export type WebhookMethod = 'GET' | 'POST';

export type DocEventName =
  | 'after_insert'
  | 'on_update'
  | 'on_submit'
  | 'on_cancel'
  | 'on_trash';

export type ApproverType = 'role' | 'user';
export type ForeachItemError = 'fail' | 'skip';
export type ForeachMode = 'sequential' | 'parallel';

/** transform.op enum (huf.ai.graph.transforms.REGISTRY). */
export type TransformOp =
  | 'select' | 'filter' | 'sort' | 'limit' | 'group_by' | 'aggregate' | 'join'
  | 'lookup' | 'batch' | 'distinct' | 'coalesce' | 'coalesce_non_empty' | 'concat_lists' | 'merge_object' | 'branch_map' | 'lower' | 'upper' | 'trim'
  | 'replace' | 'contains' | 'starts_with' | 'split_first' | 'regex_extract' | 'concat'
  | 'math' | 'date_add' | 'date_diff' | 'format_number' | 'format_date';

/**
 * ActionType: the canvas discriminator for action nodes. Each maps 1:1 onto a
 * graph-IR node type (see ACTION_TO_BACKEND_TYPE in flowSerializer.ts). Presets
 * (Send Email, Slack, Sheets, File, HTTP) are all 'tool-call'.
 */
export type ActionType =
  | 'agent-run'
  | 'tool-call'
  | 'router'
  | 'router-decision'
  | 'human.approval'
  | 'condition'
  | 'foreach'
  | 'validate'
  | 'transform'
  | 'state-get'
  | 'state-set'
  | 'state-delete'
  | 'doc-create'
  | 'code-run'
  | 'wait'
  | 'stop'
  | 'doc-get'
  | 'doc-update'
  | 'flow-call'
  | 'member-set'
  | 'send-message'
  | 'split'
  | 'parallel';

/** Wait step config (graph-IR `WaitNode`). `until` is a literal, reference or template; the timeout branch is a routing pointer. */
export type WaitMode = 'duration' | 'until' | 'resume';
export interface WaitNodeConfig {
  mode: WaitMode;
  duration?: { value?: number; unit: 'minutes' | 'hours' | 'days' };
  until?: FlowValue;
  time_zone?: string;
  resume?: { wait_for?: 'token' | 'member_reply'; timeout_ms?: number; timeout_next?: string; message?: string };
}

// ─── Trigger configs (field names == graph-IR config keys) ────────────

export interface WebhookTriggerConfig {
  type: 'webhook';
  method?: WebhookMethod;
  /** 32-256 chars; receiver compares the X-Huf-Secret header to this. Null when the server hides it from a viewer. */
  secret?: string | null;
  /** The server hid the secret because this user cannot edit the flow (never written back). */
  secret_hidden?: boolean;
}

export interface ScheduleTriggerConfig {
  type: 'schedule';
  /** 5-part cron, read on the clock of `time_zone`. */
  cron?: string;
  /** IANA zone the cron is read in. Absent means the site's time zone. */
  time_zone?: string;
}

export interface DocEventTriggerConfig {
  type: 'doc-event';
  doctype?: string;
  event?: DocEventName;
}

/** A chat message starts the flow: `trigger.gateway`, `trigger.whatsapp` or `trigger.telegram` (same shape, see lib/flow-gateway). */
export interface GatewayTriggerUiConfig {
  type: 'gateway' | 'whatsapp' | 'telegram';
  /** The Gateway record (a number or bot). Blank in a draft; publishing needs it. */
  gateway?: string;
  /** Filters as `{key, value}` pairs; labels and choices come from the server registry. */
  params?: Array<{ key: string; value: string | number | boolean | string[] | null }>;
}

/** `trigger.app`: only its app starts the flow (through start_flow_for_member); the builder shows it, never offers it. */
export interface AppTriggerConfig {
  type: 'app';
  /** The app that starts the flow, shown as "Started by <app>". */
  app?: string;
  entry_policy?: 'new_run_each_time' | 'resume_if_waiting' | 'once_per_member' | 'one_active_per_member';
}

export type TriggerConfig =
  | WebhookTriggerConfig
  | AppTriggerConfig
  | ScheduleTriggerConfig
  | DocEventTriggerConfig
  | GatewayTriggerUiConfig
  | { type: undefined };

// ─── Action configs ───────────────────────────────────────────────────
// Routing fields (next, on_error, condition on_true/on_false, router options/default,
// approve_next/reject_next/timeout_next, foreach body) are NOT config
// here: they are derived from canvas edges on every save (see FlowEdgeRoute).

export interface AgentRunActionConfig {
  type: 'agent-run';
  agent?: string;
  prompt?: string;
  prompt_bindings?: Record<string, FlowValue>;
}

/** Try again if a step fails (graph-IR `tool.call` config `retry`). Delays are whole seconds. */
export interface RetryPolicy {
  attempts: number;
  backoff: 'fixed' | 'exponential';
  delay_seconds: number;
  max_delay_seconds?: number;
}

export interface ToolCallActionConfig {
  type: 'tool-call';
  tool_id?: string;
  input?: Record<string, FlowValue>;
  timeout_ms?: number;
  approved?: boolean;
  retry?: RetryPolicy;
}

export interface RouterLlmActionConfig {
  type: 'router';
  prompt?: string;
  /** AI Model record name; absent = the provider default. */
  model?: string;
  /** What the model sees besides the prompt: `message` = the current message text only; `full` or absent = the whole run input. Kept as saved. */
  context?: 'message' | 'full';
  /**
   * Fallback target node id. Kept only while it is still a routed target of this
   * node; otherwise the serializer falls back to the first option target.
   */
  default?: string;
}

/** Split / holdout (graph-IR `split`): weighted branches (the option edges, each with a `weight` in percent) and a holdout share. */
export interface SplitActionConfig {
  type: 'split';
  /** Percent of people held out (0-100); held-out runs still walk the graph but skip marketing sends. */
  holdout?: number;
  /** Bucketing salt; defaults to the flow version on the server. */
  salt?: string;
}

/** Run in parallel (graph-IR `parallel`): its paths are the step's body edges; these are the join settings. */
export interface ParallelActionConfig {
  type: 'parallel';
  join?: 'all' | 'any' | 'first_n';
  first_n?: number;
  on_branch_error?: 'fail' | 'continue';
  max_concurrency?: number;
}

export interface RouterDecisionActionConfig {
  type: 'router-decision';
  policy?: string;
  default?: string;
}

export interface HumanApprovalActionConfig {
  type: 'human.approval';
  message?: string;
  approver_type?: ApproverType;
  approver_role?: string;
  approver_users?: string[];
  timeout_ms?: number;
  /** The card's headline (1-120 characters, `{input.field}` placeholders are filled in). */
  title?: string;
  /** Up to 6 facts the approver sees: a label (optional) and the data. */
  details?: Array<{ label?: string; value: FlowValue }>;
}

export interface ConditionActionConfig {
  type: 'condition';
  /** Restricted Python subset, subscripts not attributes: input['amount'] > 100 */
  expression?: string;
}

export interface ForeachActionConfig {
  type: 'foreach';
  items?: FlowReference;
  max_iterations?: number;
  on_item_error?: ForeachItemError;
  collect?: FlowReference;
  /** `parallel` runs the items on worker threads (needs the parallel switch); absent means one after the other. */
  mode?: ForeachMode;
  max_concurrency?: number;
  item_var?: string;
  index_var?: string;
}

export interface ValidateAssertion {
  expression: string;
  code: string;
  message: string;
}

export interface ValidateActionConfig {
  type: 'validate';
  assertions?: ValidateAssertion[];
}

export interface TransformActionConfig {
  type: 'transform';
  op?: TransformOp;
  input?: Record<string, FlowValue>;
}

export interface StateGetActionConfig {
  type: 'state-get';
  key?: FlowValue;
  default?: FlowValue;
}

export interface StateSetActionConfig {
  type: 'state-set';
  key?: FlowValue;
  value?: FlowValue;
  ttl_seconds?: FlowValue;
}

export interface StateDeleteActionConfig {
  type: 'state-delete';
  key?: FlowValue;
}

export interface DocCreateActionConfig {
  type: 'doc-create';
  doctype?: string;
  fields?: Record<string, FlowValue>;
}

/** Stop with error (graph-IR `stop`). */
export interface StopActionConfig {
  type: 'stop';
  message?: FlowValue;
}

/** Find document (graph-IR `doc.get`): by name or by matching fields. */
export interface DocGetActionConfig {
  type: 'doc-get';
  doctype?: string;
  name?: FlowValue;
  filters?: Record<string, FlowValue>;
  fields?: string[];
  on_missing?: 'error' | 'empty';
}

/** Update document (graph-IR `doc.update`). */
export interface DocUpdateActionConfig {
  type: 'doc-update';
  doctype?: string;
  name?: FlowValue;
  values?: Record<string, FlowValue>;
}

/** Remember for this person (graph-IR `member.set`): values kept for the person the run is about. */
export interface MemberSetActionConfig {
  type: 'member-set';
  vars?: Record<string, FlowValue>;
}

/** Send message (graph-IR `send.message`): one message to the run's person, always through the guard chain. */
export interface SendMessageActionConfig {
  type: 'send-message';
  gateway?: string;
  recipient?: FlowValue;
  template?: FlowValue;
  text?: FlowValue;
  variables?: string[];
  category?: 'marketing' | 'service';
  header?: Record<string, unknown>;
  language?: string;
}

/** Run another flow (graph-IR `flow.call`). */
export interface FlowCallActionConfig {
  type: 'flow-call';
  flow_id?: string;
  input?: Record<string, FlowValue>;
  mode?: 'fire_and_forget' | 'wait';
}

/** Wait (graph-IR `wait`): the canvas config is the node config plus its discriminator. */
export type WaitActionConfig = { type: 'wait' } & WaitNodeConfig;

/** Execute code (graph-IR `code.run`): sandboxed Python run under an Execution Profile. */
export interface CodeRunActionConfig {
  type: 'code-run';
  code?: string;
  /** Execution Profile name. */
  profile?: string;
  /** Data passed to the code as the `inputs` dictionary. */
  inputs?: Record<string, FlowValue>;
  timeout_s?: number;
}

/**
 * A backend node type this UI has no editor for. Kept verbatim (`backend_type` + its
 * config) so it round-trips instead of being rewritten as a tool call.
 */
export interface UnknownActionConfig {
  type: 'unknown';
  backend_type: string;
  [key: string]: unknown;
}

export type ActionConfig =
  | AgentRunActionConfig
  | ToolCallActionConfig
  | RouterLlmActionConfig
  | RouterDecisionActionConfig
  | HumanApprovalActionConfig
  | ConditionActionConfig
  | ForeachActionConfig
  | ValidateActionConfig
  | TransformActionConfig
  | StateGetActionConfig
  | StateSetActionConfig
  | StateDeleteActionConfig
  | DocCreateActionConfig
  | CodeRunActionConfig
  | WaitActionConfig
  | StopActionConfig
  | DocGetActionConfig
  | DocUpdateActionConfig
  | FlowCallActionConfig
  | MemberSetActionConfig
  | SplitActionConfig
  | ParallelActionConfig
  | SendMessageActionConfig
  | UnknownActionConfig
  | { type: undefined };

/** End node (graph-IR `output`): `value` is a Value; there is never a `next`. */
export interface EndConfig {
  value?: FlowValue;
  /** How the run reads when it ends here ("Approved", good). Absent: "Finished". */
  outcome?: EndOutcome;
}

export type OutcomeTone = 'good' | 'neutral' | 'bad';

export interface EndOutcome {
  label?: string;
  tone?: OutcomeTone;
}

// ─── Edges ────────────────────────────────────────────────────────────

/**
 * What a canvas edge means. It is also the React Flow `sourceHandle` id for every route
 * except 'next' (default handle, sourceHandle undefined).
 *  next      -> node.next
 *  error     -> node.on_error
 *  true/false-> condition on_true / on_false
 *  fallback  -> condition fallback_next (taken when the facts cannot be known)
 *  option    -> router options[] (label = edge.label)
 *  default   -> router default when it is not also an option target
 *  approve/reject/timeout -> human.approval approve_next / reject_next / timeout_next
 *  body      -> foreach body (edge to the first node of a chain; chain follows `next`)
 *  (foreach "done" edge is the plain 'next' route)
 */
export type FlowEdgeRoute =
  | 'next' | 'error' | 'true' | 'false' | 'option' | 'default'
  | 'approve' | 'reject' | 'timeout' | 'body' | 'fallback';

export interface FlowEdgeData {
  route?: FlowEdgeRoute;
  /** Switch rule check (route 'option' of router.decision); written to the option's `expression`. */
  expression?: string;
  /** Split branch share in percent (route 'option' of split); written to the option's `weight`. */
  weight?: number;
}

export interface FlowNodeData {
  label: string;
  nodeType: NodeType;
  description?: string;
  icon?: string;
  configured: boolean;
  triggerConfig?: TriggerConfig;
  actionConfig?: ActionConfig;
  /** End nodes only. */
  endConfig?: EndConfig;
  /** Turned off: the flow skips this step and carries on with the next one (linear action steps only). */
  disabled?: boolean;
  /** The author's own note about the step (Settings tab). Shown to people, never read by the flow. */
  notes?: string;
  /** Live execution status — updated via Frappe Realtime events */
  status?: 'idle' | 'running' | 'success' | 'error' | 'waiting' | 'skipped' | 'stopped';
  /** A run opened on the canvas: one plain line of what this step produced, shown on hover (never written to the flow). */
  runSummary?: string;
  /** What the card needs to know about its place in the flow, worked out once for the whole canvas (never written to the flow). */
  canvas?: CanvasNodeFacts;
  /**
   * A pinned example (stored as `_sample`: <= 8 KB, secrets hidden, editors only). A trigger: the request the flow starts
   * with (an object). Any other step: what the step produced when it was tested, as the step gives it (an object, a list or text).
   */
  sample?: unknown;
  /** When the sample was pinned (ISO time, stored as `_sample_at`). */
  sampleAt?: string;
}

/** Per-step facts the canvas works out once for every card, so a card never walks the whole flow itself. */
export interface CanvasNodeFacts {
  /** The word on the card ('ready', 'needs-setup'...) and its text. */
  status: { kind: 'ready' | 'needs-setup' | 'not-connected' | 'orphan' | 'running' | 'waiting' | 'done' | 'failed' | 'skipped' | 'stopped'; text: string };
  /** First thing missing in this step, for the tooltip of 'Needs setup'. */
  firstIssue: string | null;
  /** Nothing leads to this step. */
  orphaned: boolean;
  /** Remove this step (asks first when it has settings). */
  onDelete?: (nodeId: string) => void;
}

export type FlowNode = ReactFlowNode<FlowNodeData>;
export type FlowEdge = ReactFlowEdge;

export interface Flow {
  id: string;
  name: string;
  description?: string;
  status: FlowStatus;
  category?: string;
  nodes: FlowNode[];
  edges: FlowEdge[];
  /** First step of the "If any step fails" chain; absent = off. */
  errorHandler?: string;
  createdAt: Date;
  updatedAt: Date;
  version: number;
}

export interface FlowMetadata {
  id: string;
  name: string;
  description?: string;
  status: FlowStatus;
  category?: string;
  nodeCount: number;
  createdAt: Date;
  updatedAt: Date;
}
