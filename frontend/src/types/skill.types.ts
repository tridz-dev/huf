export type SkillSourceType = 'Local' | 'Git' | 'Common Destination' | 'App Provided' | 'MCP';
export type SkillDiscoveryMode = 'sep2640' | 'index' | 'resources';
export type SkillStatus = 'Draft' | 'Active' | 'Error' | 'Disabled';
export type SkillKnowledgeMode = 'Mandatory' | 'Optional';
export type SkillPromptUsage = 'System' | 'User';

export interface SkillTool {
  name?: string;
  tool: string;
  tool_name?: string;
  description?: string;
  required?: 0 | 1 | boolean;
}

export interface SkillKnowledge {
  name?: string;
  knowledge_source: string;
  source_name?: string;
  mode: SkillKnowledgeMode;
  max_chunks?: number;
  token_budget?: number;
}

export interface SkillPrompt {
  name?: string;
  prompt: string;
  title?: string;
  usage: SkillPromptUsage;
}

export interface SkillMcpServer {
  name?: string;
  mcp_server: string;
  server_name?: string;
  enabled?: 0 | 1 | boolean;
}

export interface SkillFile {
  name?: string;
  file_path: string;
  content?: string | null;
  size?: number;
  digest?: string | null;
  mime_type?: string | null;
}

/** A client allowed to see a published skill (MCP Capability Client row). */
export interface SkillPublishedClient {
  name?: string;
  client_type: 'Huf API Key' | 'OAuth Client' | 'External Agent Connection';
  client_ref: string;
  notes?: string | null;
}

/** What `preview_skill_md` returns: the SKILL.md a skill renders to and what still blocks publishing it. */
export interface SkillMdPreview {
  name: string;
  skill_md: string;
  frontmatter: Record<string, unknown>;
  blockers: string[];
}

export interface SkillDoc {
  name: string;
  owner: string;
  creation: string;
  modified: string;
  modified_by: string;
  docstatus: number;
  idx: number;
  doctype: 'Skill';

  skill_name: string;
  title: string;
  description?: string | null;
  skill_category?: string | null;
  version?: string | null;
  author?: string | null;
  source_type: SkillSourceType;
  source_url?: string | null;
  source_path?: string | null;
  source_ref?: string | null;
  provider_app?: string | null;
  source_mcp_server?: string | null;
  source_digest?: string | null;
  discovery_mode?: SkillDiscoveryMode | null;
  last_refreshed?: string | null;
  publish_over_mcp?: 0 | 1;
  /** Agent Skills frontmatter fields. */
  license?: string | null;
  compatibility?: string | null;
  allowed_tools?: string | null;
  /** JSON object text mapping strings to strings. */
  skill_metadata?: string | null;
  published_clients?: SkillPublishedClient[];
  /** Set by the server when an MCP-imported skill was converted to a local one. */
  converted_from_mcp?: 0 | 1;
  confirm_publish_converted?: 0 | 1;
  /** Set by the server when a file in the app folder could not be stored. */
  files_incomplete?: 0 | 1;
  status: SkillStatus;
  skill_icon?: string | null;
  instructions?: string | null;
  auto_load?: 0 | 1;

  skill_tools?: SkillTool[];
  skill_knowledge?: SkillKnowledge[];
  skill_prompts?: SkillPrompt[];
  skill_mcp_servers?: SkillMcpServer[];
  skill_files?: SkillFile[];
}

export interface AgentSkillRow {
  name?: string;
  skill: string;
  skill_name?: string;
  mode: SkillKnowledgeMode;
  auto_load?: 0 | 1 | boolean;
  priority?: number;
  description?: string;
}

export interface SkillOption {
  value: string;
  label: string;
  description?: string;
}

export interface McpSkillEntry {
  uri: string;
  skill_path?: string;
  name: string;
  description?: string;
  discovery_mode: SkillDiscoveryMode;
  file_count: number;
  declared_bytes?: number | null;
  text_file_count?: number;
  supported: boolean;
  unsupported_reason?: string | null;
  warnings?: string[];
}

export interface McpSkillDiscovery {
  server: string;
  skills: McpSkillEntry[];
  /** skill:// URI -> name of the Skill already imported from it */
  already_imported: Record<string, string>;
}

export interface McpSkillImportResult {
  skill: string;
  status: SkillStatus;
  source_digest?: string;
  discovery_mode?: SkillDiscoveryMode;
  files_stored: string[];
  files_skipped: Array<{ file_path: string; reason: string }>;
  warnings: string[];
}

export interface McpSkillDiff {
  added: string[];
  removed: string[];
  changed: string[];
  instructions_changed: boolean;
  description_changed: boolean;
  /** path -> unified diff text (SKILL.md plus each changed file) */
  diffs: Record<string, string>;
}

export interface McpSkillRefreshResult {
  skill: string;
  changed: boolean;
  applied: boolean;
  local_edits: boolean;
  warnings?: string[];
  diff?: McpSkillDiff;
  status?: SkillStatus;
  reset_to_draft?: boolean;
  /** True when the skill has no recorded import baseline, so local edits cannot be ruled out. */
  baseline_unknown?: boolean;
  /** Server-provided explanation to show with `baseline_unknown`. */
  notice?: string;
}

export interface McpServerOption {
  name: string;
  server_name: string;
  description?: string | null;
}
