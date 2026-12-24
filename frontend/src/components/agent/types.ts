import * as z from 'zod';

/** Ceiling on what a run pinned to a Huf Desktop may do on that computer, per capability. */
export const DESKTOP_ACCESS_LEVELS = ['off', 'ask', 'allowed'] as const;
export type DesktopAccessLevel = (typeof DESKTOP_ACCESS_LEVELS)[number];

/** The seven per-capability selectors, in display order. Fieldnames match the Agent doctype. */
export const DESKTOP_ACCESS_FIELDS = [
  { name: 'desktop_access_cli', label: 'Run commands' },
  { name: 'desktop_access_files', label: 'Files' },
  { name: 'desktop_access_skills', label: 'Local skills' },
  { name: 'desktop_access_local_mcp', label: 'Local MCP servers' },
  { name: 'desktop_access_browser', label: 'Browser' },
  { name: 'desktop_access_installs', label: 'Installs' },
  { name: 'desktop_access_processes', label: 'Background processes' },
] as const;
export type DesktopAccessFieldName = (typeof DESKTOP_ACCESS_FIELDS)[number]['name'];

const desktopAccessSchema = z.enum(DESKTOP_ACCESS_LEVELS).optional();

/** Read a stored level, treating anything unknown or missing as the server default (`allowed`). */
export function toDesktopAccessLevel(value: unknown): DesktopAccessLevel {
  return (DESKTOP_ACCESS_LEVELS as readonly string[]).includes(value as string)
    ? (value as DesktopAccessLevel)
    : 'allowed';
}

/** Min 0 matches the Agent doctype (non_negative); 0 means "use the default" on the server. */
const limit = (label: string, min: number, max: number) =>
  z.number().int(`${label} must be a whole number`).min(min, `${label} must be at least ${min}`).max(max, `${label} must be at most ${max}`).optional();

export const agentFormSchema = z.object({
  agent_name: z.string().min(1, 'Agent name is required'),
  agent_modality: z.enum(['Text', 'Voice', 'Both']).default('Both'),
  provider: z.string().optional(),
  model: z.string().optional(),
  temperature: z.number().min(0).max(2),
  top_p: z.number().min(0).max(1),
  disabled: z.boolean(),
  allow_chat: z.boolean(),
  persist_conversation: z.boolean(),
  persist_user_history: z.boolean(),
  enable_multi_run: z.boolean(),
  run_immediately: z.boolean().optional(),
  description: z.string().optional(),
  instructions: z.string(),

  default_plan: z.array(
    z.object({
      name: z.string().optional(),
      step_index: z.number().default(0),
      status: z.enum(["pending", "in_progress", "done", "failed"]).default("pending"),
      instruction: z.string().default(""),
      output_ref: z.string().nullish().transform((v) => v ?? "")
    })
  ).default([]),

  prompt_mode: z.enum(["Local", "Template"]).default("Local"),
  starter_prompts: z.array(
    z.object({
      name: z.string().optional(),
      prompt_text: z.string().min(1, 'Prompt text is required'),
    })
  ).max(3, 'A maximum of 3 starter prompts is allowed.').default([]),
  agent_prompt: z.string().optional(),
  prompt_version_locked: z.boolean().optional(),
  template_version_at_attach: z.number().optional(),
  allow_all_users: z.boolean().default(false),
  allow_connected_computers: z.boolean().optional(),
  allow_guest: z.boolean().default(false),
  allowed_users: z.array(z.string()).default([]),
  allowed_roles: z.array(z.string()).default([]),
  copied_from_prompt: z.string().nullable().optional(),
  enable_prompt_caching: z.boolean().optional(),
  cache_control_type: z.string().optional(),
  cache_system_message: z.boolean().optional(),
  cache_conversation_history: z.boolean().optional(),
  prompt_cache_mode: z.enum(['Auto', 'Off', 'Advanced']).default('Auto').optional(),
  context_strategy: z.string().optional(),
  summary_model: z.string().optional(),
  summary_ratio: z.number().optional(),
  summary_prompt_mode: z.enum(["Local", "Template"]).default("Local"),
  summary_prompt_template: z.string().optional(),
  summary_prompt_version_locked: z.boolean().optional(),
  summary_template_version_at_attach: z.number().optional(),
  summary_prompt: z.string().optional(),
  history_limit: limit('History limit', 0, 1000),
  max_knowledge_tokens: limit('Knowledge tokens', 0, 100000),
  max_turns: limit('Max turns', 0, 1000000),
  max_context_chars: limit('Context characters', 0, 1000000),
  desktop_access_cli: desktopAccessSchema,
  desktop_access_files: desktopAccessSchema,
  desktop_access_skills: desktopAccessSchema,
  desktop_access_local_mcp: desktopAccessSchema,
  desktop_access_browser: desktopAccessSchema,
  desktop_access_installs: desktopAccessSchema,
  desktop_access_processes: desktopAccessSchema,
  allow_remote_desktop: z.boolean().optional(),
  enable_conversation_data: z.boolean().optional(),
  inject_conversation_data: z.boolean().optional(),
  conversation_data_api_permission: z.string().optional(),
  autonaming_of_conversation_title: z.boolean().optional(),
  enable_memory: z.boolean().optional(),
  memory_policy: z.string().optional(),
  enable_memory_search_tool: z.boolean().optional(),
  enable_memory_write_tool: z.boolean().optional(),

  reasoning_mode: z.enum(['Auto', 'Off', 'On']).default('Auto').optional(),
  reasoning_effort: z.enum(['Auto', 'Low', 'Medium', 'High']).default('Auto').optional(),
  reasoning_budget_tokens: z.number().optional(),
  reasoning_summary: z.enum(['None', 'Concise', 'Detailed']).default('None').optional(),

  agent_color: z
    .string()
    .optional()
    .refine(
      (v) => v === undefined || v === '' || /^#[0-9A-Fa-f]{6}$/.test(v),
      { message: 'Use a hex color including #, e.g. #6366F1' },
    ),
  show_tool_execution_details: z.boolean().optional(),

  agent_skill: z.array(
    z.object({
      name: z.string().optional(),
      skill: z.string().min(1, 'Skill is required'),
      mode: z.enum(['Mandatory', 'Optional']).default('Mandatory'),
      auto_load: z.boolean().default(true),
      priority: z.number().default(0),
      description: z.string().optional(),
    })
  ).default([]),

  // Voice
  voice_enabled: z.boolean().optional(),
  voice_engine: z.string().optional(),
  voice_config: z.string().optional(),
  voice_greeting: z.string().optional(),
  voice_language: z.string().optional(),

  // Advanced model overrides
  image_generation_model: z.string().optional(),
  tts_model: z.string().optional(),
  tts_voice: z.string().optional(),
  stt_model: z.string().optional(),

  embed_enabled: z.boolean().optional(),
  publishable_key: z.string().optional(),
  allowed_origins: z.string().optional(),

  allow_file_upload: z.boolean().optional(),
  enable_ocr: z.boolean().optional(),
  max_upload_size_mb: z.number().int().nonnegative().optional(),

  allow_code_execution: z.boolean().optional(),
  execution_profile: z.string().optional(),
  execution_shared_dir_limit_mb: z.number().int().nonnegative().optional(),
  allow_ssh: z.boolean().optional(),
  ssh_connections: z.array(z.string()).default([]),

  allow_ask_user: z.boolean().optional(),
  allow_rich_elements: z.boolean().optional(),
  allow_document_artifacts: z.boolean().optional(),

  allowed_models: z.array(
    z.object({
      name: z.string().optional(),
      provider: z.string().optional(),
      model: z.string().optional(),
      enable_auto_routing: z.boolean().optional(),
      routing_description: z.string().optional(),
      priority: z.number().optional(),
    })
  ).default([]),
}).superRefine((values, ctx) => {
  if (values.agent_modality !== 'Voice') {
    if (!values.provider?.trim()) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["provider"],
        message: 'Provider is required',
      });
    }
    if (!values.model?.trim()) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["model"],
        message: 'Model is required',
      });
    }
  }
  if (values.prompt_mode !== "Template" && !values.instructions?.trim()) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["instructions"],
      message: 'Add instructions so it knows what to do',
    });
  }
  if (values.prompt_mode === "Template" && !values.agent_prompt?.trim()) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["agent_prompt"],
      message: 'Select an Agent Prompt when using Template mode',
    });
  }
  if (
    values.context_strategy === "Summarize" &&
    values.summary_prompt_mode === "Template" &&
    !values.summary_prompt_template?.trim()
  ) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["summary_prompt_template"],
      message: 'Select an Agent Summary Prompt when using Template mode for Summary Prompt',
    });
  }
});

export type AgentFormValues = z.infer<typeof agentFormSchema>;
