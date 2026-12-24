export type AIProvider = {
  name: string;
  provider_name: string;
  provider_brand?: string;
  /** 1 when this is a self-hosted/local endpoint (Ollama, LM Studio, ...). */
  is_local_llm?: number;
  /** Base URL for local endpoints, e.g. http://host.docker.internal:11434 */
  api_base_url?: string;
  /** How this provider is accessed: API, Local Endpoint, or Subscription CLI. */
  provider_mode?: 'API' | 'Local Endpoint' | 'Subscription CLI';
  /** Billing method: API, Subscription, Local, or Unknown. */
  billing_mode?: 'API' | 'Subscription' | 'Local' | 'Unknown';
  /** Linked Subscription Runtime, set when provider_mode is 'Subscription CLI'. */
  subscription_runtime?: string;
};

export type AIModel = {
  name: string;
  model_name: string;
  provider: string;
  modalities?: string;
  use_custom_pricing?: number;
  price_source?: PriceSource;
  input_cost_per_1m_tokens?: number | null;
  output_cost_per_1m_tokens?: number | null;
  cached_input_cost_per_1m_tokens?: number | null;
  cached_input_write_cost_per_1m_tokens?: number | null;
  supports_reasoning?: number;
  reasoning_config_override?: string;
  disable_ask_user?: number;
  disable_rich_elements?: number;
  disable_document_artifacts?: number;
};

export type ToolType =
  | "Get Document"
  | "Get Multiple Documents"
  | "Get List"
  | "Create Document"
  | "Create Multiple Documents"
  | "Update Document"
  | "Update Multiple Documents"
  | "Delete Document"
  | "Delete Multiple Documents"
  | "Submit Document"
  | "Cancel Document"
  | "Get Amended Document"
  | "Custom Function"
  | "App Provided"
  | "Attach File to Document"
  | "Send Email"
  | "Get Report Result"
  | "Get Value"
  | "Set Value"
  | "GET"
  | "POST"
  | "Run Agent"
  | "Client Side Tool"
  | "Get Conversation Data"
  | "Set Conversation Data"
  | "Load Conversation Data"
  | "Perplexity Search"
  | "Code Execution"
  | "Transcription"
  /**
   * @deprecated Legacy value kept for backward compatibility with saved docs.
   * New tools should use "Transcription" (displayed as "Audio Transcription").
   */
  | "Speech to Text";

export type AgentToolFunctionRef = {
  name: string;
  tool_name: string;
  description?: string;
  types?: ToolType;
  reference_doctype?: string;
  function_path?: string;
  provider_app?: string;
  tool_type?: string; // Link to Agent Tool Type
  service?: string; // Link to Integration Service that must be connected
};

export type AgentToolType = {
  name: string;
  name1: string; // The display name of the tool type
};

export type AgentCategory = "Sales" | "Support" | "Operations" | "Marketing" | "Finance" | "HR" | "General";
export type AgentVisibility = "Private" | "Team" | "Global";
export type AgentEnvironment = "Dev" | "Prod";
export type AgentStatus = "Draft" | "Active" | "Archived";

export type ScheduledInterval = "Hourly" | "Daily" | "Weekly" | "Monthly" | "Yearly";
export type DocEventType = "before_insert" | "after_insert" | "validate" | "before_save" | "after_save" | "before_submit" | "on_submit" | "on_update" | "after_submit" | "on_cancel" | "before_rename" | "after_rename" | "on_trash" | "after_delete";
export type TriggerType = "Schedule" | "Doc Event" | "Webhook" | "App Event" | "Manual";

export type AgentTrigger = {
  id: string;
  trigger_type: TriggerType;
  active: boolean;

  // Schedule fields
  schedule_interval?: ScheduledInterval;
  interval_count?: number;
  last_execution?: string;
  next_execution?: string;

  // Doc Event fields
  reference_doctype?: string;
  doc_event?: DocEventType;
  condition?: string;

  // Webhook fields
  webhook_url?: string;
  webhook_slug?: string;

  // App Event fields
  app_name?: string;
  event_name?: string;

  created_at?: string;
  updated_at?: string;
};

export type Agent = {
  name: string;
  agent_name: string;
  provider: string;
  model: string;
  description?: string;
  instructions: string;
  temperature?: number;
  top_p?: number;
  disabled?: boolean;
  allow_chat?: boolean;
  is_system?: boolean;
  persist_conversation?: boolean;
  reasoning_mode?: "Auto" | "Off" | "On";
  reasoning_effort?: "Auto" | "Low" | "Medium" | "High";
  reasoning_budget_tokens?: number;
  reasoning_summary?: "None" | "Concise" | "Detailed";
  triggers: AgentTrigger[];
  tags?: string[];
  category?: AgentCategory;
  visibility?: AgentVisibility;
  environment?: AgentEnvironment;
  status?: AgentStatus;
  tools: AgentToolFunctionRef[];
  stats?: {
    conversations: number;
    lastRunAt?: string;
    successRate?: number;
    avgCost?: number;
    avgLatencyMs?: number;
    token24h?: { input: number; output: number; total: number };
  };
  created_at?: string;
  updated_at?: string;
};

export type AgentConversation = {
  name: string;
  title: string;
  agent: string;
  session_id?: string;
  is_active: boolean;
  total_messages: number;
  last_message_at?: string;
};

export type AgentMessage = {
  name: string;
  conversation: string;
  role: "user" | "agent" | "system";
  content: string;
  created_at: string;
};

export type AgentRun = {
  name: string;
  conversation: string;
  agent: string;
  prompt: string;
  response?: string;
  status: "Started" | "Queued" | "Success" | "Failed" | "Waiting Authentication";
  error_message?: string;
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
  total_cost?: number;
  latency_ms?: number;
  reasoning_snapshot?: string;
  created_at: string;
};

export interface AgentPermissionUserRow {
  user: string;
}

export interface AgentPermissionRoleRow {
  role: string;
}

export interface AgentKnowledgeRow {
  name?: string;
  knowledge_source: string;
  /** 0 = linked but turned off (the agent does not use it). Missing means on. */
  enabled?: 0 | 1;
  mode: 'Mandatory' | 'Optional';
  priority: number;
  max_chunks: number;
  token_budget: number;
  description?: string;
}

export interface AgentSkillRow {
  name?: string;
  skill: string;
  skill_name?: string;
  mode: 'Mandatory' | 'Optional';
  auto_load?: 0 | 1 | boolean;
  priority?: number;
  description?: string;
}

export interface AgentOrchestrationPlanRow {
  name?: string;
  step_index: number;
  status: "pending" | "in_progress" | "done" | "failed";
  instruction: string;
  output_ref: string;
}

export interface AgentStarterPromptRow {
  name?: string;
  prompt_text: string;
}
/**
 * Agent document type from Frappe
 * Represents the raw Agent document structure from Frappe database
 * Based on the Agent doctype schema
 */
export interface AgentDoc {
  // Standard Frappe fields
  name: string;
  owner: string;
  creation: string;
  modified: string;
  modified_by: string;
  docstatus: number;
  idx: number;
  doctype: "Agent";

  // Agent specific fields
  agent_name: string;
  agent_modality?: "Text" | "Voice" | "Both";
  provider: string;
  model: string;
  provider_brand?: string | null;
  disabled: number; // 0 or 1
  temperature: number;
  top_p: number;
  allow_chat: number; // 0 or 1
  persist_conversation: number; // 0 or 1
  persist_user_history: number; // 0 or 1
  enable_multi_run: number; // 0 or 1
  is_scheduled: number; // 0 or 1
  scheduled_interval: ScheduledInterval | null;
  interval_count: number | null;
  last_execution: string | null;
  next_execution: string | null;
  reference_doctype: string | null;
  condition: string | null;
  is_doc_event: number; // 0 or 1
  doc_event: DocEventType | null;
  description?: string | null;
  instructions: string;
  starter_prompts?: AgentStarterPromptRow[];
  agent_tool: AgentToolFunctionRef[]; // Array of agent tool references
  agent_knowledge?: AgentKnowledgeRow[];
  agent_skill?: AgentSkillRow[];
  agent_mcp_server?: Array<{
    mcp_server: string;
    enabled: 0 | 1;
  }>;
  last_run?: string | null; // Last execution timestamp
  total_run?: number; // Total number of runs
  agent_color?: string | null; // Hex color code for agent background
  show_tool_execution_details?: 0 | 1; // 0 or 1
  allow_all_users?: boolean;
  allow_connected_computers?: 0 | 1;
  allow_guest?: boolean;
  is_system?: number; // 0 or 1 — system agents are locked and hidden from non-admins
  allowed_users?: AgentPermissionUserRow[];
  allowed_roles?: AgentPermissionRoleRow[];
  default_plan: AgentOrchestrationPlanRow[];
  prompt_mode: 'Local' | 'Template';
  agent_prompt?: string;
  prompt_version_locked?: number; // 0 or 1
  template_version_at_attach?: number; // Version number when prompt was attached
  copied_from_prompt?: string | null; // Name of the prompt this agent was copied from, if any
  enable_prompt_caching?: number; // 0 or 1
  cache_control_type?: string | null; // ephemeral or auto (DocType)
  cache_system_message?: number; // 0 or 1
  cache_conversation_history?: number; // 0 or 1
  prompt_cache_mode?: 'Auto' | 'Off' | 'Advanced' | null;
  context_strategy?: string | null; // Summarize, FIFO, or None
  summary_model?: string | null; // AI Model name for summarization when strategy is Summarize
  summary_ratio?: number | null; // Ratio of history to summarize (0-1)
  summary_prompt_mode?: 'Local' | 'Template';
  summary_prompt_template?: string | null;
  summary_prompt_version_locked?: number; // 0 or 1
  summary_template_version_at_attach?: number;
  summary_prompt?: string | null;
  history_limit?: number | null; // Maximum number of messages to keep
  reasoning_mode?: 'Auto' | 'Off' | 'On' | null;
  reasoning_effort?: 'Auto' | 'Low' | 'Medium' | 'High' | null;
  reasoning_budget_tokens?: number | null;
  reasoning_summary?: 'None' | 'Concise' | 'Detailed' | null;
  max_knowledge_tokens?: number | null; // Maximum tokens for knowledge context
  max_turns?: number | null; // Maximum consecutive turns/steps
  max_context_chars?: number | null; // Maximum characters for tool results before truncation
  /** Desktop access ceiling per capability: what a run pinned to a Huf Desktop may do there. */
  desktop_access_cli?: 'off' | 'ask' | 'allowed';
  desktop_access_files?: 'off' | 'ask' | 'allowed';
  desktop_access_skills?: 'off' | 'ask' | 'allowed';
  desktop_access_local_mcp?: 'off' | 'ask' | 'allowed';
  desktop_access_browser?: 'off' | 'ask' | 'allowed';
  desktop_access_installs?: 'off' | 'ask' | 'allowed';
  desktop_access_processes?: 'off' | 'ask' | 'allowed';
  /** Allow runs started from a web or mobile client (same user) to use a desktop with remote control on. */
  allow_remote_desktop?: number; // 0 or 1
  enable_conversation_data?: number; // 0 or 1
  inject_conversation_data?: number; // 0 or 1
  conversation_data_api_permission?: '' | 'Read' | 'Write';
  autonaming_of_conversation_title?: number; // 0 or 1
  enable_memory?: number; // 0 or 1
  memory_policy?: string | null;
  enable_memory_search_tool?: number; // 0 or 1
  enable_memory_write_tool?: number; // 0 or 1

  // Voice
  voice_enabled?: number; // 0 or 1
  voice_engine?: string | null; // Link to Voice Engine
  voice_config?: string | null; // JSON-encoded engine-specific config
  voice_greeting?: string | null;

  // Advanced model overrides
  image_generation_model?: string | null;
  tts_model?: string | null;
  tts_voice?: string | null;
  stt_model?: string | null;
  embed_enabled?: 0 | 1;
  publishable_key?: string | null;
  allowed_origins?: string | null;
  allow_file_upload?: 0 | 1;
  enable_ocr?: 0 | 1;
  max_upload_size_mb?: number | null;
  allow_code_execution?: 0 | 1;
  execution_profile?: string | null; // Link to Execution Profile
  execution_shared_dir_limit_mb?: number | null;

  // Execution policy (advanced): run turns directly instead of queue-first
  run_immediately?: 0 | 1;
  allow_ssh?: 0 | 1;
  allow_ask_user?: 0 | 1;
  allow_rich_elements?: 0 | 1;
  allow_document_artifacts?: 0 | 1;
  ssh_connections?: Array<{
    name?: string;
    ssh_connection: string;
    host?: string;
    username?: string;
    enabled?: 0 | 1 | boolean;
  }>;

  // Allowed model overrides for routing
  allowed_models?: Array<{
    name?: string;
    provider?: string;
    model?: string;
    enable_auto_routing?: 0 | 1;
    routing_description?: string | null;
    priority?: number | null;
  }>;

  // Decision Runtime bindings
  decision_bindings?: Array<{
    name?: string;
    surface: string;
    policy: string;
    mode: 'Off' | 'Shadow' | 'Advise' | 'Enforce';
    latency_budget_ms?: number;
    priority?: number;
    enabled?: 0 | 1;
  }>;
}

export type EffectivePricingRates = {
  input: number | null;
  output: number | null;
  cache_read: number | null;
  cache_write: number | null;
};

/** A price list choice usable at every level (Agent Settings default, provider, model). */
export type GlobalPriceSource = 'Automatic' | 'genai-prices' | 'models.dev' | 'LiteLLM';
/** AI Provider price source: a list choice, or follow the global default. */
export type ProviderPriceSource = 'Use global default' | GlobalPriceSource;
/** AI Model price source: a list choice, Custom rates, or follow the provider. */
export type PriceSource = 'Use provider default' | GlobalPriceSource | 'Custom';
export type PriceSourceLevel = 'model' | 'provider' | 'global';

export type EffectivePricing = {
  source: 'custom' | 'genai_prices' | 'models_dev' | 'litellm' | 'local_no_pricing' | 'none';
  rates: EffectivePricingRates;
  litellm_rates: EffectivePricingRates | null;
  price_source?: PriceSource;
  /** The list choice in force after global, provider and model settings are combined. */
  effective_price_source?: PriceSource;
  price_source_level?: PriceSourceLevel;
  price_source_provider?: string | null;
  price_source_inherited?: string;
  custom_rates?: EffectivePricingRates | null;
  genai_rates?: EffectivePricingRates | null;
  /** True when the genai-prices list was not synced in the last 14 days (or never). */
  genai_stale?: boolean;
  genai_synced_at?: string | null;
  genai_tiered?: boolean;
  /** Input-token count above which the higher tier rate applies; null when unknown. */
  genai_tier_threshold?: number | null;
  genai_status?: string | null;
  modelsdev_rates?: EffectivePricingRates | null;
  modelsdev_stale?: boolean;
  modelsdev_synced_at?: string | null;
  modelsdev_status?: string | null;
  pricing_version?: string | null;
  litellm_version?: string | null;
  custom_overrides_litellm: boolean;
  /** How the active price was chosen, e.g. "Automatic -> genai-prices (fresh)". */
  resolution_path?: string | null;
  /** When the list behind the active price was last synced. */
  synced_at?: string | null;
  /** Negotiated discount that would apply to new runs of this model. */
  discount_rule?: { type?: string; percent?: number | null; rule_ref?: string | null; level?: string | null } | null;
};
