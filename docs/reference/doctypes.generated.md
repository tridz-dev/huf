# DocType reference (generated)

**Generated file — do not hand-edit.** Regenerate with `python3 docs/reference/generate_doctypes.py`. Source of truth is `huf/huf/doctype/*/*.json`; if this file and the schema ever disagree, the schema wins and this file is stale — regenerate it.

157 DocTypes as of this generation.

## Agent

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent/agent.json`
- **Naming**: field:agent_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent_name` | Data | required | A unique name for this agent. |
| `agent_modality` | Select -> Text, Voice, Both | required | What this agent talks to users through. 'Text' hides Voice tab and voice/TTS settings. 'Voice' hides the LLM/text-model settings and text-only tabs (Tools, Knowledge, Skills) not used by a realtime voice call. 'Both' shows everything (default, matches prior behavior). |
| `provider` | Link -> AI Provider |  | The AI provider that will power this agent (e.g., OpenAI, OpenRouter). |
| `model` | Link -> AI Model |  | The specific AI model to use from the selected provider (e.g., gpt-4-turbo). |
| `tts_model` | Link -> AI Model |  | Specific model for Text-to-Speech (Audio Generation). If unset, defaults to the provider's default TTS model. |
| `tts_voice` | Data |  | Voice to use for TTS (e.g. alloy, echo, onyx). |
| `prompt_mode` | Select -> Local, Template |  | How this agent's prompt is managed. 'Local' uses the instructions field below. 'Template' links to a reusable Agent Prompt. |
| `agent_prompt` | Link -> Agent Prompt |  | Link to a reusable prompt template from the Agent Prompt library. |
| `prompt_version_locked` | Check |  | If checked, this agent will stay on the prompt version it was attached to, ignoring newer versions. |
| `template_version_at_attach` | Int |  | The version number of the prompt template when it was attached to this agent. |
| `copied_from_prompt` | Link -> Agent Prompt |  | If this agent was detached from a template, this tracks the original prompt for traceability. |
| `copied_from_summary_prompt` | Link -> Agent Summary Prompt |  | If this agent was detached from a summary prompt template, this tracks the original summary prompt for traceability. |
| `instructions` | Code |  | The system prompt or instructions that define the agent's personality, goals, and constraints. This is the core logic of the agent. |
| `starter_prompts` | Table -> Agent Starter Prompt |  | Up to 3 starter prompts shown to users when starting a chat with this agent. |
| `voice_enabled` | Check |  | Let users talk to this agent, not just type. Voice and text are two ways into the same agent — the same instructions, tools and knowledge apply. |
| `voice_engine` | Link -> Voice Engine |  | Which system runs the voice conversation. |
| `voice_config` | Code |  | Engine-specific settings, declared by the selected engine. Managed by the Voice tab in the HUF UI. |
| `voice_language` | Data |  | Leave empty to auto-detect: the agent understands and replies in the language spoken. Set a language code or name (e.g. ml, Malayalam) to force transcription and replies into it. |
| `voice_greeting` | Small Text |  | What the agent says first when a call starts. |
| `embed_enabled` | Check |  | Allow this agent to be embedded on external websites using a publishable key. |
| `publishable_key` | Data |  | Auto-generated. Safe to expose in client-side code — scoped to this agent only. |
| `allowed_origins` | Small Text |  | One origin per line, e.g. https://example.com — requests from any other origin will be rejected. |
| `temperature` | Float |  | What sampling temperature to use, between 0 and 2. Higher values like 0.8 will make the output more random, while lower values like 0.2 will make it more focused and deterministic. |
| `agent_tool` | Table -> Agent Tool |  | The set of tools this agent is allowed to use to interact with the system. |
| `agent_mcp_server` | Table -> Agent MCP Server |  | External MCP servers this agent can use for additional tools |
| `top_p` | Float |  | An alternative to sampling with temperature, called nucleus sampling, where the model considers the results of the tokens with top_p probability mass. So 0.1 means only the tokens comprising the top 10% probability mass are considered.  We generally recommend altering this or temperature but not both. |
| `async` | Check |  | Async |
| `run_immediately` | Check |  | If checked, planning and runs execute immediately in the request. Default is to queue (recommended for stability). Existing agents retain their setting. |
| `disabled` | Check |  | If checked, this agent will be disabled and will not run. |
| `allow_chat` | Check |  | If checked, this agent can be interacted with in the Agent Chat window. |
| `persist_conversation` | Check |  | If checked, the conversation history with this agent will be saved and loaded for future sessions. |
| `agent_knowledge` | Table -> Agent Knowledge |  | Knowledge Sources |
| `agent_skill` | Table -> Agent Skill |  | Reusable skill bundles attached to this agent. |
| `context_strategy` | Select -> Summarize, FIFO, None |  | Choose 'Summarize' to compress old messages via an LLM, or 'FIFO' to simply drop the oldest messages. |
| `history_limit` | Int |  | Max messages before strategy triggers. |
| `summary_ratio` | Float |  | Fraction of history to compress (e.g., 0.7 = 70%). |
| `summary_model` | Link -> AI Model |  | Dedicated lightweight model for this task. |
| `summary_prompt_mode` | Select -> Local, Template |  | How this agent's conversation summary prompt is managed. 'Local' uses the summary prompt field below. 'Template' links to a reusable Agent Summary Prompt. |
| `summary_prompt_template` | Link -> Agent Summary Prompt |  | Link to a reusable summary prompt template from the Agent Summary Prompt library for conversation summarization. |
| `summary_prompt_version_locked` | Check |  | If checked, this agent will stay on the summary prompt version it was attached to, ignoring newer versions. |
| `summary_template_version_at_attach` | Int |  | The version number of the summary prompt template when it was attached to this agent. |
| `summary_prompt` | Code |  | The prompt used to summarize conversation history when the context strategy is 'Summarize'. Leave blank to use the system default. |
| `max_knowledge_tokens` | Int |  | Maximum tokens to use for injected knowledge context. |
| `max_turns` | Int |  | Consecutive actions in a single run. |
| `reasoning_mode` | Select -> Auto, Off, On |  | Auto delegates to provider/model defaults. On forces reasoning. Off disables reasoning. |
| `reasoning_effort` | Select -> Auto, Low, Medium, High |  | Portable effort level for reasoning models (low, medium, high). |
| `reasoning_budget_tokens` | Int |  | Explicit token budget for thinking models (primarily Anthropic extended thinking). |
| `reasoning_summary` | Select -> None, Concise, Detailed |  | Reasoning summary preference (for supported Response APIs). |
| `description` | Small Text |  | A short summary describing what this agent does or is designed for. |
| `last_run` | Datetime |  | Last Run |
| `total_run` | Int |  | Total Run |
| `persist_user_history` | Check |  | For automations with a Dedicated conversation, keeps a separate conversation per initiating user (the user who made the change, or the run-as user for schedules and webhooks) when checked; otherwise one shared conversation is used. Guest runs always start a new conversation. New and No-UI modes are unaffected. |
| `provider_brand` | Data |  | Provider Brand |
| `enable_multi_run` | Check |  | Enables multi-step planning and execution. If enabled, the agent will analyze the request to create a step-by-step plan (or use a Default Plan) and execute them sequentially. |
| `prompt_cache_mode` | Select -> Auto, Off, Advanced |  | How HUF places prompt-cache breakpoints. Auto lets HUF choose the provider-appropriate plan. Off disables all HUF-injected cache controls. Advanced exposes granular per-segment controls. |
| `enable_prompt_caching` | Check |  | Enable prompt caching to cache repeated prompt content and reduce token costs. Only works with supported providers (OpenAI, Anthropic, Bedrock, Deepseek). |
| `cache_control_type` | Select -> ephemeral, auto |  | Cache control type: 'ephemeral' for Anthropic (charges for cache writes), 'auto' for OpenAI/Deepseek (automatic caching). |
| `cache_system_message` | Check |  | Cache the system message/instructions to avoid re-sending them on every request. |
| `cache_conversation_history` | Check |  | Cache conversation history messages to reduce token usage in multi-turn conversations. |
| `default_plan` | Table -> Agent Orchestration Plan |  | Default Plan |
| `allow_guest` | Check |  | If checked, anyone who can reach the API can run this agent without logging in. Guest access is governed by this field alone; Allowed Users and Allowed Roles are never evaluated for unauthenticated callers. |
| `allowed_users` | Table MultiSelect -> Agent User |  | Users who may run this agent. If both Allowed Users and Allowed Roles are empty, every logged-in user may run this agent. |
| `allowed_roles` | Table MultiSelect -> Agent Role |  | Roles that may run this agent. If both Allowed Users and Allowed Roles are empty, whether every logged-in user may run this agent depends on the Allow All Users setting below. |
| `allow_all_users` | Check |  | If checked (and both Allowed Users and Allowed Roles are empty), every logged-in user may run this agent. If unchecked, an agent with empty Allowed Users and Allowed Roles is closed to everyone except its owner, System Manager, and holders of the agent.view_all or agent.edit capability. New agents default to closed (unchecked); existing agents are migrated to preserve their current open behaviour. |
| `allowed_models` | Table -> Agent Allowed Model |  | Allowed provider/model overrides. An empty list means only the agent's configured model is accepted; any override attempt requires the agent.model.override capability. A non-empty list restricts overrides to the models in it (subject to the same capability check for access control). |
| `enable_conversation_data` | Check |  | If enabled, the agent can store key-value pairs in the conversation context. |
| `enable_lazy_tools` | Check |  | Load tool definitions (including MCP tools) only when the agent needs them, to reduce token usage. The agent searches for a tool, loads it, and can use it in the same run. |
| `inject_conversation_data` | Check |  | Auto-injects all active memory items into the LLM system prompt on every turn. Disabling this avoids 'Context Bloat' (saving tokens/cost and improving speed) and allows on-demand access strictly through the 'get_conversation_data' tool. |
| `conversation_data_api_permission` | Select -> (blank), Read, Write |  | Select API access level. 'Read' allows reading only. 'Write' allows reading and writing. |
| `enable_memory` | Check |  | Enable long-term, scoped memory for this agent. |
| `memory_policy` | Link -> Memory Policy |  | Policy governing memory capture and retrieval. |
| `enable_memory_search_tool` | Check |  | Automatically provide the agent with a tool to search memory records. |
| `enable_memory_write_tool` | Check |  | Automatically provide the agent with a tool to save new memory records. |
| `image_generation_model` | Link -> AI Model |  | Optional: Link specific Model for Image generation tool otherwise default model of the Agent's provider will be used |
| `agent_color` | Data |  | This color will be used to display as the background color of Agent Avatar in Agent Chat. Enter color code including #, ex: #6366F1  |
| `autonaming_of_conversation_title` | Check |  | If enabled, the conversation title will be automatically updated based on the initial context. |
| `stt_model` | Link -> AI Model |  | Specific model for Speech-to-Text (Audio Transcription). If unset, defaults to the provider's default STT model. |
| `allow_file_upload` | Check |  | Allow users to attach files (documents, images) in chat for this agent. |
| `enable_ocr` | Check |  | Route uploaded documents through the OCR extraction pipeline instead of vision/local extraction only. |
| `max_upload_size_mb` | Int |  | Maximum size (in MB) for a single uploaded file. Capped by the global 25 MB limit. |
| `allow_code_execution` | Check |  | Explicit second confirmation enabling the Python Code Execution tool for this agent. The tool stays inert until this is checked and an Execution Profile is selected. |
| `execution_profile` | Link -> Execution Profile |  | Execution Profile that caps modules, network, filesystem, broker capabilities, and resource limits for code runs. If unset, the Code Execution tool remains inert. |
| `execution_shared_dir_limit_mb` | Int |  | Optional per-agent cap (MB) on the per-conversation shared directory. Leave blank to use the Execution Profile default. |
| `allow_ssh` | Check |  | Explicitly allow this agent to use allowlisted SSH Connections. |
| `ssh_connections` | Table -> Agent SSH Connection |  | SSH Connections |
| `max_context_chars` | Int |  | Maximum characters allowed for tool results before truncating and applying include_reference context policy. |
| `show_tool_execution_details` | Check |  | Enable to display tool execution status and responses in the agent output. This includes whether each tool call is completed and its corresponding result. |
| `allow_ask_user` | Check |  | Let the agent ask structured clarifying questions (buttons, single/multi-choice, yes/no) in chat via the ask_user tool, instead of only plain text. Has no effect unless the ask_user tool is also attached to this agent. |
| `allow_rich_elements` | Check |  | Let the agent render inline charts, HTML/SVG/mermaid previews, and generated-media elements as rich elements instead of plain markdown text. |
| `allow_document_artifacts` | Check |  | Let the agent author long-form documents as artifacts (Markdown/HTML) and, when the export/redline tools are attached, export or redline them. |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |
| `is_system` | Check |  | Is System |
| `conversation_retention_policy` | Select -> allow_hide, allow_archive, allow_trash, allow_delete |  | Maximum destructive action a user may take on their own conversations with this agent. |
| `trash_retention_days` | Int |  | Days before trashed conversations are auto-purged. 0 = purge immediately, -1 = never auto-purge. |
| `message_retention_days` | Int |  | -1 = retain forever. |
| `auto_archive_after_days` | Int |  | 0 = disabled. |
| `desktop_access_cli` | Select -> off, ask, allowed |  | CLI (run commands) |
| `desktop_access_files` | Select -> off, ask, allowed |  | Files |
| `desktop_access_skills` | Select -> off, ask, allowed |  | Local skills |
| `desktop_access_local_mcp` | Select -> off, ask, allowed |  | Local MCP servers |
| `desktop_access_browser` | Select -> off, ask, allowed |  | Browser |
| `desktop_access_installs` | Select -> off, ask, allowed |  | Installs |
| `desktop_access_processes` | Select -> off, ask, allowed |  | Background processes |
| `allow_remote_desktop` | Check |  | Allow runs started from a web or mobile client (same user) to use this agent's tools on a desktop that has remote control enabled. |
| `solution` | Link -> Solution |  | Solution this agent belongs to. |
| `agent_icon` | Data |  | lucide icon name |
| `seed_snapshot` | Long Text |  | Seed Snapshot |

## Agent Allowed Model (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_allowed_model/agent_allowed_model.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `provider` | Link -> AI Provider |  | Provider |
| `model` | Link -> AI Model |  | Model |

## Agent Chat

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_chat/agent_chat.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `chat_ui` | HTML |  | Chat UI |
| `agent` | Link -> Agent |  | Agent |

## Agent Context Artifact

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_context_artifact/agent_context_artifact.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `agent_run` | Link -> Agent Run |  | Agent Run |
| `artifact_type` | Select -> JSON, File, Text |  | Artifact Type |
| `summary` | Small Text |  | Summary |
| `payload_json` | Code |  | Payload JSON |
| `payload_file` | Attach |  | Payload File |
| `payload_bytes` | Int |  | Byte size of the payload at creation (File content length, or the UTF-8 length of the inline/spilled JSON or Text). Denormalized so per-conversation quota checks (T-11b, F-17) do not have to re-read every attached File. |
| `reference_doctype` | Link -> DocType |  | Reference DocType |
| `reference_name` | Dynamic Link |  | Reference Name |
| `visibility` | Select -> user_visible, model_visible, ui_only, audit_only, developer_only |  | Visibility |
| `context_policy` | Select -> include_full, include_summary, include_reference, include_on_demand, exclude, transient_only, token_budgeted, provider_cached |  | Context Policy |
| `token_estimate` | Int |  | Token Estimate |
| `expires_on` | Datetime |  | Expires On |

## Agent Conversation

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_conversation/agent_conversation.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data |  | Auto-generated title based on the first few interactions of the conversation. |
| `status` | Select -> Active, Hidden, Archived, Trashed, Deleted |  | Status |
| `pinned` | Check |  | Pinned |
| `trashed_at` | Datetime |  | Trashed At |
| `archived_at` | Datetime |  | Archived At |
| `summary` | Long Text |  | Rolling summary of the conversation context, used when the history limit is exceeded. |
| `agent` | Link -> Agent |  | The AI Agent configuration used for this conversation. |
| `model` | Link -> AI Model |  | The specific AI model (e.g., GPT-4) used by the agent during this session. |
| `created_at` | Datetime |  | Timestamp when the conversation started. |
| `last_activity` | Datetime |  | Timestamp of the most recent message or activity in this conversation. |
| `is_active` | Check |  | Indicates if the conversation is currently active. Archived conversations may be read-only. |
| `total_messages` | Int |  | Total count of messages exchanged in this conversation. |
| `total_input_tokens` | Int |  | Cumulative number of input tokens sent to the LLM. |
| `total_output_tokens` | Int |  | Cumulative number of output tokens received from the LLM. |
| `total_tokens` | Int |  | Total token usage (Input + Output) for this conversation. |
| `total_cost` | Currency |  | Estimated total cost of the conversation based on model pricing. |
| `project` | Link -> HUF Project |  | The HUF Project this conversation is associated with. |
| `session_id` | Data | required | Unique identifier for the session, often linked to a browser session or API client. |
| `channel` | Data |  | The communication channel (e.g., 'API', 'WhatsApp', 'Desk'). |
| `external_id` | Data |  | Optional external reference ID (e.g., a WhatsApp phone number or external user ID). |
| `conversation_data` | JSON |  | Persistent memory store for the agent. Contains structured key-value pairs (user preferences, constraints, etc.) that survive summarization. |
| `execution_host` | Select -> server, desktop |  | Where this conversation's runs execute. A desktop-hosted conversation always runs on its host device and never falls back to the server. Set at creation, not editable. |
| `host_device_id` | Data |  | Public id of the desktop (derived from its public key). Never a credential. |
| `host_workspace_fingerprint` | Data |  | Host Workspace Fingerprint |
| `host_label` | Data |  | Human label of the host, shown as a badge in conversation lists. |
| `solution` | Link -> Solution |  | Solution |

## Agent Decision Binding (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_decision_binding/agent_decision_binding.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `surface` | Select -> Model Routing, Tool Selection, Skill Selection, Procedure Selection, Context Relevance, Input Guardrail, Output Guardrail, Output Verification | required | Surface |
| `policy` | Link -> Decision Policy | required | Policy |
| `mode` | Select -> Off, Shadow, Enforce | required | Mode |
| `priority` | Int |  | Priority |
| `enabled` | Check |  | Enabled |

## Agent Execution Approval

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_execution_approval/agent_execution_approval.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent_tool_call` | Link -> Agent Tool Call | required | The agent tool call that is paused pending this approval. |
| `execution_kind` | Select -> code_execution, ssh_exec |  | Execution Kind |
| `requested_capability` | Data |  | The broker capability (dot-string) the sandbox requested, e.g. doc.create or http.request. |
| `code_ref` | Data |  | Hash / artifact reference of the code to be executed. Never stores raw code. |
| `status` | Select -> Pending, Approved, Rejected, Expired |  | Status |
| `expires_on` | Datetime |  | When this approval request expires if left undecided. |
| `requested_by` | Link -> User |  | The user who requested this execution / triggered the approval request. Used to prevent self-approval. |
| `approver_role` | Link -> Role |  | Optional role whose members may approve this execution. |
| `approver_users` | Table MultiSelect -> Agent User |  | Specific users who may approve this execution. |
| `decided_by` | Link -> User |  | Decided By |
| `decided_at` | Datetime |  | Decided At |
| `comment` | Small Text |  | Comment |

## Agent Flow Run

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_flow_run/agent_flow_run.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `flow_definition` | Link -> Flow Definition | required | Flow Definition |
| `flow_id` | Data |  | Flow ID |
| `flow_version` | Int |  | Flow Version |
| `pinned_fingerprint` | Data |  | sha256 of the definition content this run pinned at start. Immutable for the life of the run. |
| `pinned_definition` | JSON |  | The exact graph this run executes, snapshotted at start. |
| `mode` | Select -> Normal, Agentic |  | Mode |
| `status` | Select -> Queued, Running, Waiting Approval, Waiting User, Waiting Code, Waiting Timer, Success, Failed, Cancelled |  | Status |
| `resume_at` | Datetime |  | Resume At |
| `member_key` | Data |  | Member Key |
| `parent_run` | Link -> Agent Flow Run |  | Parent Run |
| `parent_node` | Data |  | Parent Node |
| `trigger_type` | Select -> Manual, Webhook, Schedule, Doc Event, Gateway, App |  | Trigger Type |
| `run_mode` | Select -> Real, Test |  | A test run reads for real but never sends or changes anything outside the flow. |
| `current_node_id` | Data |  | Current Node ID |
| `hop_count` | Int |  | Hop Count |
| `max_hops` | Int |  | Max Hops |
| `last_agent_run` | Link -> Agent Run |  | Last Agent Run |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `context_json` | JSON |  | Context JSON |
| `trigger_payload` | JSON |  | Trigger Payload |
| `waiting` | JSON |  | Waiting |
| `last_error` | Small Text |  | Last Error |
| `outcome_label` | Data |  | What the run came to for the business, from the End step's outcome ('Approved', 'Rejected'...). |
| `outcome_tone` | Select -> (blank), good, neutral, bad |  | Outcome Tone |
| `started_at` | Datetime |  | Started At |
| `completed_at` | Datetime |  | Completed At |
| `gateway_event` | Link -> Gateway Event |  | Gateway Event |
| `requester_external_id` | Data |  | Requester external ID |
| `requester_user` | Link -> User |  | Requester user |
| `replied_via_tool` | Check |  | Set when a reply tool already answered the chat message, so the End output is not sent again. |
| `owner_app` | Data |  | Copied from the flow when the run is created. |

## Agent Function Params (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_function_params/agent_function_params.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `label` | Data | required | Label |
| `fieldname` | Data | required | Fieldname |
| `type` | Select -> string, integer, number, float, boolean, object, array | required | Type |
| `required` | Check |  | Required |
| `description` | Small Text |  | Description |
| `options` | Small Text |  | Options |
| `child_table_name` | Data |  | Child Table Name |

## Agent Knowledge (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_knowledge/agent_knowledge.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `knowledge_source` | Link -> Knowledge Source | required | Knowledge Source |
| `mode` | Select -> Mandatory, Optional | required | Mode |
| `priority` | Int |  | Priority |
| `max_chunks` | Int |  | Max Chunks |
| `token_budget` | Int |  | Token Budget |
| `description` | Small Text |  | Description |

## Agent MCP Server (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_mcp_server/agent_mcp_server.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `mcp_server` | Link -> MCP Server | required | MCP Server |
| `enabled` | Check |  | Enabled |
| `server_url` | Data |  | Server URL |
| `tool_count` | Int |  | Number of tools available from this MCP server |

## Agent Message

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_message/agent_message.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `user` | Data |  | User |
| `conversation_index` | Int |  | Index in Conversation |
| `content` | Code |  | Content |
| `kind` | Select -> (blank), Message, Tool Call, Tool Result, Status, Error, Image, Audio, Video |  | Kind |
| `role` | Select -> user, tool, agent, system |  | Role |
| `session_id` | Data |  | Session ID |
| `is_agent_message` | Check |  | Is Agent Message |
| `provider` | Link -> AI Provider |  | Provider |
| `model` | Link -> AI Model |  | Model |
| `agent` | Link -> Agent |  | Agent |
| `agent_run` | Link -> Agent Run |  | Run |
| `status` | Select -> (blank), Started, Queued, Completed, Failed |  | Status |
| `tool_call` | Link -> Agent Tool Call |  | Tool Calll |
| `tool_name` | Data |  | Tool Name |
| `tool_args` | JSON |  | Tool Args |
| `tool_status` | Data |  | Tool Status |
| `tool_call_id` | Long Text |  | Tool Call ID |
| `tool_calls` | JSON |  | Tool Calls |
| `raw_payload` | JSON |  | Raw Provider Payload |
| `content_type` | Select -> (blank), Text, JSX, Mermaid, Markdown, Artifact, HTML, Image |  | Content Type |
| `generated_image` | Attach Image |  | Generated Image |
| `generated_audio` | Attach |  | Generated Audio |
| `generated_video` | Attach |  | Generated Video |
| `tts_model` | Link -> AI Model |  | AI Model used for Text-to-Speech in this audio message. |
| `tts_voice` | Data |  | Voice to use for TTS (e.g. alloy, echo, onyx). |
| `stt_model` | Link -> AI Model |  | AI model used for Speech-to-Text transcription in this audio message. |
| `voice_message` | Attach |  | Voice Message |
| `context_policy` | Select -> include_full, include_summary, include_reference, include_on_demand, exclude, transient_only, token_budgeted, provider_cached |  | Context Policy |
| `record_kind` | Select -> message, tool_call, tool_result, retrieval_context, result_snapshot, artifact, summary, status, error, debug_trace |  | Record Kind |
| `context_summary` | Small Text |  | Context Summary |
| `reference_doctype` | Data |  | Reference DocType |
| `reference_name` | Data |  | Reference Name |
| `visibility` | Select -> user_visible, model_visible, ui_only, audit_only, developer_only |  | Visibility |
| `token_estimate` | Int |  | Token Estimate |

## Agent Orchestration

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_orchestration/agent_orchestration.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent` | Link -> Agent |  | Agent |
| `status` | Select -> Planned, Running, Paused, Completed, Failed, Cancelled |  | Status |
| `current_step` | Int |  | Current Step |
| `last_run_at` | Datetime |  | Last Run |
| `error_log` | Small Text |  | Error Log |
| `agent_orchestration_plan` | Table -> Agent Orchestration Plan |  | Plan |
| `scratchpad` | Code |  | Scratchpad |
| `parent_run` | Link -> Agent Run |  | Parent Run |
| `conversation` | Link -> Agent Conversation |  | conversation |

## Agent Orchestration Plan (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_orchestration_plan/agent_orchestration_plan.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `step_index` | Int |  | Step Index |
| `status` | Select -> pending, in_progress, done, failed |  | Status |
| `instruction` | Long Text |  | Instruction |
| `output_ref` | Long Text |  | Output |

## Agent Procedure

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_procedure/agent_procedure.json`
- **Naming**: By script

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `procedure_id` | Data | required | Logical identity of the procedure, shared across all its versions. Not unique alone -- the docname (procedure_id-vN) is the unique key. |
| `procedure_name` | Data | required | Procedure Name |
| `version` | Int |  | Set automatically on insert: max(version) for this procedure_id, plus one. Immutable after insert -- this row IS that version (I6). |
| `status` | Select -> Draft, Testing, Active, Disabled, Archived |  | Status |
| `tier` | Select -> System, Compiled, Draft |  | D12 locking tier. System: admin-only, shipped templates. Compiled: nobody hand-edits, admin activates. Draft: author edits. |
| `schema_version` | Data |  | Graph IR schema_version (spec/graph-ir.md section 2), not this DocType's own change history. |
| `fingerprint` | Data |  | sha256 hex digest over the canonical form of definition_json (spec/graph-ir.md section 7). Identifies content; never recomputed or edited after insert. |
| `definition_json` | JSON | required | The full graph document (spec/graph-ir.md section 2), profile="procedure". Immutable after insert -- a content change always produces a new version row (I6), never an update to this one. |
| `input_schema` | JSON |  | Input Schema |
| `output_schema` | JSON |  | Output Schema |
| `applicability` | JSON |  | definition_json.contract.applies_when -- the predicate list evaluated before node 0. |
| `permission_envelope` | JSON |  | definition_json.contract.permission_envelope -- compiled READ/WRITE/HTTP/CODE ceiling (I1: still intersected with user/agent/tool/profile at runtime). |
| `is_read_only` | Check |  | Derived: not contains_writes. |
| `contains_writes` | Check |  | Derived: permission_envelope.write is non-empty. I8: a write procedure is never auto-activated. |
| `contains_code` | Check |  | Derived: permission_envelope.code is not "none"/empty. |
| `provenance` | JSON |  | Free-form record of how this version came to exist (e.g. mined-from-runs metadata, compiler version, author notes). Out of scope: the compiler itself (T-02/T-20 only define the field). |
| `created_from_agent` | Link -> Agent |  | Created From Agent |
| `created_from_runs` | JSON |  | List of Agent Run names this version was mined/compiled from, if applicable. |
| `confidence` | Float |  | 0-1 confidence score from the compiler/promotion process (T-50 validation harness reads/writes this in later waves). |
| `is_system` | Check |  | Derived from tier (System/Compiled => 1, Draft => 0) at validate time. Drives huf.ai.system_records locking -- never set directly. |
| `updated_by` | Link -> User |  | Updated By |
| `updated_at` | Datetime |  | Updated At |
| `approval_status` | Select -> Not Requested, Pending Review, Approved, Rejected |  | Manual-approval gate for write Procedures (is_read_only=0). Read-only Procedures don't need this -- they bind directly. Only System Manager/Huf Manager can move this to Approved/Rejected (see huf.ai.procedure.approval_api). |
| `approved_by` | Link -> User |  | Set by huf.ai.procedure.approval_api.approve_procedure -- never set directly. |
| `approved_at` | Datetime |  | Set by huf.ai.procedure.approval_api.approve_procedure -- never set directly. |
| `approval_note` | Small Text |  | Approval Note |

## Agent Procedure Binding

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_procedure_binding/agent_procedure_binding.json`
- **Naming**: AGPB-.#####

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent` | Link -> Agent | required | The Agent this Procedure is bound to. Binding, not an Agent Tool Function row per pair (GOAL.md 3.1) -- exposure to the model is computed at runtime from enabled bindings, in huf.ai.sdk_tools. |
| `procedure` | Link -> Agent Procedure | required | The exact Agent Procedure VERSION row this binding pins (docname procedure_id-vN). Promotion/rollback is changing this link on the binding -- an atomic binding move (I6) -- never editing the Procedure row it points at. |
| `procedure_id` | Data |  | Denormalized from procedure.procedure_id at validate time. Read-only. |
| `version` | Int |  | Denormalized from procedure.version at validate time. Read-only. |
| `enabled` | Check |  | Only an enabled binding is exposed to the model at runtime. Only one enabled binding may exist per (agent, procedure_id) at a time -- disable the old binding (or let promotion move this one's `procedure` link) rather than adding a second enabled row for the same logical procedure. |
| `priority` | Int |  | Higher priority bindings are exposed first when an agent's enabled binding count exceeds the per-agent cap (huf.ai.graph.procedure_binding.get_binding_cap). Ties broken by modified time. |
| `fallback_enabled` | Check |  | Whether T-32's fallback protocol may fall back to the agentic path when this bound procedure's run fails. Does not itself invoke anything -- read by T-32. |
| `health` | Select -> Unknown, Healthy, Degraded, Unhealthy |  | Rolling health signal for this binding, maintained by T-33's monitoring (out of scope here). Never gates exposure by itself in this wave. |

## Agent Procedure Run

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_procedure_run/agent_procedure_run.json`
- **Naming**: AGPR-.#####

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `procedure` | Link -> Agent Procedure | required | The specific Agent Procedure version this run executes. |
| `procedure_id` | Data |  | Denormalized from procedure.procedure_id for grouping/reporting across versions of the same logical procedure. |
| `status` | Select -> Queued, Running, Paused, Completed, Failed, Cancelled |  | Status |
| `agent_run` | Link -> Agent Run |  | Telemetry linkage (I5): Agent Run -> Agent Procedure Run -> many Agent Tool Call. |
| `automation` | Link -> Automation |  | Set when this run was started by an Automation. |
| `automation_trigger` | Link -> Automation Trigger |  | Automation Trigger |
| `pinned_fingerprint` | Data | required | fingerprint of procedure at the moment this run started. Execution and resume always read pinned_definition_json below, never procedure's current version (I6, GT-01) -- procedure may move on to a newer version while this run is still in flight. |
| `pinned_definition_json` | JSON | required | Exact copy of procedure.definition_json captured at run creation. The runtime executes this copy, never a re-fetch of Agent Procedure. |
| `input_payload` | JSON |  | Input Payload |
| `output_payload` | JSON |  | Output Payload |
| `started_at` | Datetime |  | Started At |
| `completed_at` | Datetime |  | Completed At |
| `steps` | Table -> Agent Procedure Step |  | Per-node state, one row per graph node visited. A frontier, not a single cursor (GT-02) -- see Agent Procedure Step. |
| `completed_steps` | JSON |  | List of node_ids that reached Completed. Denormalized read-convenience over steps (GOAL.md 2.4); T-32 reads this. |
| `failed_step` | Data |  | node_id of the step that failed and stopped the run, if any. |
| `committed_writes` | JSON |  | Writes that succeeded and cannot be rolled back -- T-32 fallback protocol must never retry these. |
| `pending_writes` | JSON |  | Writes that were planned/attempted but whose outcome is unconfirmed. |
| `intermediate_outputs` | JSON |  | Node outputs produced so far, keyed by node_id -- lets a resumed/fallback run reuse prior work instead of recomputing (subject to I7 budget rules). |
| `error` | JSON |  | Structured failure detail: {node_id, type, message, ...}. Not a raw traceback string -- see GOAL.md section 2.4. |
| `safe_recovery_actions` | JSON |  | Actions T-32's fallback protocol may safely take given committed_writes/pending_writes (e.g. retry, skip, escalate to agentic execution per I9). |

## Agent Procedure Step (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_procedure_step/agent_procedure_step.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `node_id` | Data | required | Graph node id this row tracks (spec/graph-ir.md Node.id). |
| `node_type` | Data |  | Node Type |
| `status` | Select -> Pending, Ready, Running, Completed, Failed, Skipped |  | Per-node state, independent of every other step -- this is the frontier: many rows may be Ready/Running at once (T-30 bounded-parallel scheduler reads/writes this), unlike Flow Run's single current_node_id (GT-02). |
| `attempt` | Int |  | Attempt |
| `parent_step` | Data |  | node_id of the foreach/parallel node whose body/branch this step belongs to, if any. Null for main-chain steps. |
| `started_at` | Datetime |  | Started At |
| `completed_at` | Datetime |  | Completed At |
| `output_json` | JSON |  | Output JSON |
| `error` | Small Text |  | Error |
| `operation_key` | Data |  | Human-legible operation identity, e.g. '<procedure>:<node>:<target>'. Not run-scoped (D5) -- companion to idempotency_key, never used for dedup matching itself. |
| `idempotency_key` | Data |  | Content-derived dedup key (D5): sha256(procedure version + procedure name + normalised inputs + target document identity). Not run-scoped -- the same key across two different Agent Procedure Runs is what proves cross-run idempotency, not just retry-within-a-run safety. |
| `recovery_mode` | Select -> (blank), retry, resume, abort, compensate |  | Declared in the graph (node.config.recovery), never inferred at runtime (GOAL.md 2.3): retry / resume / abort / compensate. Only set for write-classified tool.call steps. |

## Agent Prompt

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_prompt/agent_prompt.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data | required | Title |
| `slug` | Data |  | URL-friendly identifier for this prompt template. Auto-generated from title if left blank. |
| `category` | Link -> Agent Prompt Category |  | Category |
| `description` | Small Text |  | Description |
| `is_active` | Check |  | Whether this prompt template is active and available for use. |
| `is_system` | Check |  | System prompts are managed by HUF and cannot be edited by users. |
| `visibility` | Select -> Public, App, Private |  | Controls who can see and use this prompt template. |
| `tags` | Small Text |  | Comma-separated tags for search and filtering. |
| `prompt_body` | Code | required | The prompt template content. This is the system prompt or instructions text. |
| `version` | Int |  | Version number of this prompt. Incremented on each new version. |
| `is_latest` | Check |  | Marks this as the latest version in the prompt lineage. |
| `previous_version` | Link -> Agent Prompt |  | Link to the previous version of this prompt template. |
| `forked_from` | Link -> Agent Prompt |  | If this prompt was forked from another, link to the original prompt. |
| `prompt_group` | Data |  | Shared identifier across all versions of the same prompt lineage. Auto-set on creation. |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |

## Agent Prompt Category

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_prompt_category/agent_prompt_category.json`
- **Naming**: field:category_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `category_name` | Data | required | Category Name |
| `description` | Small Text |  | Description |
| `icon` | Data |  | Icon |
| `color` | Data |  | Hex color code for the category badge, e.g. #6366F1 |
| `parent_category` | Link -> Agent Prompt Category |  | Optional parent category for hierarchical grouping. |

## Agent Role (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_role/agent_role.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `role` | Link -> Role |  | Role |

## Agent Run

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_run/agent_run.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `agent` | Link -> Agent |  | Agent |
| `prompt_template` | Link -> Agent Prompt |  | Prompt Template |
| `status` | Select -> (blank), Started, Queued, Success, Failed |  | Status |
| `error_code` | Data |  | Error Code |
| `error_message` | Long Text |  | Error Message |
| `tool_setup_warnings` | Long Text |  | Tool Setup Warnings |
| `audit_incomplete` | Long Text |  | Audit Incomplete |
| `response` | Code |  | Response |
| `prompt` | Code |  | Prompt |
| `sequence` | Int |  | Sequence |
| `idempotency_key` | Data |  | Idempotency Key |
| `runtime_context` | JSON |  | Runtime Context |
| `start_time` | Datetime |  | Time stamp before requesting provider API.  |
| `end_time` | Datetime |  | Time stamp after provider response is completely generated. |
| `input_tokens` | Int |  | Number of tokens fed into the model for this response.   |
| `usage_snapshot` | JSON |  | Normalized telemetry snapshot. Null values mean the provider did not report that metric. |
| `reasoning_snapshot` | JSON |  | Reasoning telemetry snapshot containing requested vs resolved policies, native parameters, and fallback details. |
| `output_tokens` | Int |  | Number of tokens in the model response.   |
| `cached_tokens` | Int |  | Number of cached tokens that were reused from prompt cache (reduces cost). |
| `billed_input_tokens` | Int |  | Sum of prompt_tokens across all rounds of this run. The cost-bearing number. |
| `peak_context_tokens` | Int |  | prompt_tokens of the largest single round. The correct numerator for context-window fullness. Never sum this across runs. |
| `cache_creation_tokens` | Int |  | Cache write tokens. Promoted from usage_snapshot so it can be aggregated in SQL. |
| `total_tokens` | Int |  | Promoted from usage_snapshot so it can be aggregated in SQL. |
| `cache_skipped_unsupported_model` | Check |  | Cache Skipped (Unsupported Model) |
| `round_count` | Int |  | Number of LLM completions performed for this run. One Agent Run is not one model call. |
| `model_context_window` | Int |  | Snapshotted at call time so later AI Model edits cannot rewrite history. |
| `provider_path` | Select -> (blank), litellm, legacy_fallback |  | Which provider path served this run. legacy_fallback drops cache and cost data. |
| `execution_mode` | Select -> (blank), sync, stream |  | Whether this run used the sync or streaming completion path. |
| `cost` | Float |  | Cost of generating this response. Might not be accurate. |
| `cost_source` | Select -> unknown, provider_reported, custom, litellm |  | Cost Source |
| `cost_calculation_status` | Select -> calculated, unavailable, failed |  | Cost Calculation Status |
| `provider` | Link -> AI Provider |  | Provider |
| `model` | Link -> AI Model |  | Model |
| `parent_run` | Link -> Agent Run |  | Parent Run |
| `is_child` | Check |  | Is child |
| `agent_orchestration` | Link -> Agent Orchestration |  | Agent Orchestration |
| `budget_deadline_at` | Datetime |  | The wall-clock deadline when the run started. |
| `budget_depth` | Int |  | The depth of this run in the recursion chain. |
| `budget_ancestry` | JSON |  | List of parent run IDs in the ancestry chain (stored as JSON). |
| `budget_spend_usd` | Float |  | Actual spend for this run in USD. |
| `reference_doctype` | Link -> DocType |  | Reference DocType |
| `reference_name` | Dynamic Link |  | Reference Name |
| `automation` | Link -> Automation |  | Automation |
| `automation_trigger` | Link -> Automation Trigger |  | Automation Trigger |
| `call_recording` | Attach |  | Call Recording |
| `knowledge_sources_used` | JSON |  | Knowledge Sources Used |
| `chunks_injected` | Int |  | Chunks Injected |
| `flow_run` | Link -> Agent Flow Run |  | Flow Run |
| `flow_node_id` | Data |  | Flow Node ID |
| `flow_id` | Data |  | Flow ID |
| `run_kind` | Select -> agent, tool, orchestrator, memory_extraction, draft_test |  | Run Kind |
| `gateway` | Link -> Gateway |  | Gateway |
| `gateway_event` | Link -> Gateway Event |  | Gateway Event |
| `requester_external_id` | Data |  | Requester external ID |
| `requester_user` | Link -> User |  | Requester user |
| `solution` | Link -> Solution |  | Solution |

## Agent Run Analytics Rollup

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_run_analytics_rollup/agent_run_analytics_rollup.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `bucket_start` | Datetime |  | Bucket Start |
| `granularity` | Select -> hour, day |  | Granularity |
| `dimension_key` | Data |  | Dimension Key |
| `agent` | Link -> Agent |  | Agent |
| `provider` | Link -> AI Provider |  | Provider |
| `model` | Link -> AI Model |  | Model |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `run_kind` | Data |  | Run Kind |
| `run_count` | Int |  | Run Count |
| `success_count` | Int |  | Success Count |
| `failed_count` | Int |  | Failed Count |
| `input_tokens` | Int |  | Input Tokens |
| `output_tokens` | Int |  | Output Tokens |
| `cached_tokens` | Int |  | Cached Tokens |
| `cache_creation_tokens` | Int |  | Cache Creation Tokens |
| `total_cost` | Float |  | Total Cost |
| `composition_totals` | JSON |  | Summed context-composition segment tokens for this bucket. Keys mirror Agent Run usage_snapshot segment categories. Null means not measured, which is not the same as zero. |
| `duration_ms_sum` | Float |  | Duration Sum (ms) |
| `duration_count` | Int |  | Duration Count |
| `last_recomputed_at` | Datetime |  | Last Recomputed At |

## Agent Run Analytics Rollup Archive

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_run_analytics_rollup_archive/agent_run_analytics_rollup_archive.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `bucket_start` | Datetime |  | Bucket Start |
| `granularity` | Select -> hour, day |  | Granularity |
| `dimension_key` | Data |  | Dimension Key |
| `agent` | Link -> Agent |  | Agent |
| `provider` | Link -> AI Provider |  | Provider |
| `model` | Link -> AI Model |  | Model |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `run_kind` | Data |  | Run Kind |
| `run_count` | Int |  | Run Count |
| `success_count` | Int |  | Success Count |
| `failed_count` | Int |  | Failed Count |
| `input_tokens` | Int |  | Input Tokens |
| `output_tokens` | Int |  | Output Tokens |
| `cached_tokens` | Int |  | Cached Tokens |
| `cache_creation_tokens` | Int |  | Cache Creation Tokens |
| `total_cost` | Float |  | Total Cost |
| `composition_totals` | JSON |  | Summed context-composition segment tokens for this bucket. Keys mirror Agent Run usage_snapshot segment categories. Null means not measured, which is not the same as zero. |
| `duration_ms_sum` | Float |  | Duration Sum (ms) |
| `duration_count` | Int |  | Duration Count |
| `last_recomputed_at` | Datetime |  | Last Recomputed At |
| `archived_at` | Datetime |  | Archived At |

## Agent Run Feedback

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_run_feedback/agent_run_feedback.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `feedback` | Select -> (blank), Thumbs Up, Thumbs Down |  | Feedback |
| `comments` | Small Text |  | Comments |
| `agent` | Link -> Agent |  | Agent |
| `provider` | Link -> AI Provider |  | Provider |
| `model` | Link -> AI Model |  | Model |
| `agent_message` | Link -> Agent Message |  | Agent Message |

## Agent Run Prompt Snapshot

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_run_prompt_snapshot/agent_run_prompt_snapshot.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent_run` | Link -> Agent Run | required | Agent Run |
| `agent` | Link -> Agent |  | Agent |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `captured_at` | Datetime | required | Captured At |
| `system_prompt` | Long Text | required | The exact assembled system prompt this run received, verbatim. Opt-in only (site_config huf_retain_system_prompts_enabled) -- only ever written when a site operator has explicitly turned this on. May contain memory-block and knowledge-base text; treat as sensitive. |

## Agent Settings (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_settings/agent_settings.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `default_provider` | Link -> AI Provider |  | Default Provider |
| `default_model` | Link -> AI Model |  | Default Model |
| `allow_self_approval` | Check |  | Allow a user who requested a code/SSH execution to also approve their own request. Off by default (fail-closed); only enable on single-operator sites where the requester and the only available approver are the same person. |
| `allow_code_in_flows` | Check |  | Lets Flows run Python code inside a sandbox. Off by default. Also needs the server switch huf_python_execution_enabled in the site configuration. |
| `max_turns_ceiling` | Int |  | Server-side maximum turns for any agent run. Individual agents with higher max_turns will be clamped to this ceiling at run time. |
| `max_depth` | Int |  | Maximum recursion depth for agent-to-agent calls. |
| `deadline_seconds` | Int |  | Wall-clock deadline per run in seconds. |
| `spend_cap_usd` | Currency |  | Per-chain cumulative spend cap in USD. 0 means unlimited. |
| `skill_destinations` | JSON |  | JSON list of common skill destinations. Example: {"huf-skills": {"repo_url": "https://github.com/tridz-dev/huf-skills", "path": "skills", "ref": "main"}} |
| `last_skill_scans` | JSON |  | Last Skill Scans |

## Agent Skill (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_skill/agent_skill.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `skill` | Link -> Skill | required | Skill |
| `mode` | Select -> Mandatory, Optional | required | Mode |
| `auto_load` | Check |  | Auto Load |
| `priority` | Int |  | Priority |
| `description` | Small Text |  | Override the skill description shown to this agent. |

## Agent SSH Connection (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_ssh_connection/agent_ssh_connection.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `ssh_connection` | Link -> SSH Connection | required | SSH Connection |
| `host` | Data |  | Host |
| `username` | Data |  | Username |
| `enabled` | Check |  | Connection Enabled |

## Agent Starter Prompt (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_starter_prompt/agent_starter_prompt.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `prompt_text` | Small Text | required | Prompt Text |

## Agent Summary Prompt

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_summary_prompt/agent_summary_prompt.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data | required | Title |
| `slug` | Data |  | URL-friendly identifier for this summary prompt template. Auto-generated from title if left blank. |
| `category` | Link -> Agent Summary Prompt Category |  | Category |
| `description` | Small Text |  | Description |
| `is_active` | Check |  | Whether this summary prompt template is active and available for use. |
| `is_system` | Check |  | System prompts are managed by HUF and cannot be edited by users. |
| `visibility` | Select -> Public, App, Private |  | Controls who can see and use this summary prompt template. |
| `tags` | Small Text |  | Comma-separated tags for search and filtering. |
| `prompt_body` | Code | required | The summary prompt template content. This is the prompt text used to summarize conversation history. |
| `version` | Int |  | Version number of this summary prompt. Incremented on each new version. |
| `is_latest` | Check |  | Marks this as the latest version in the summary prompt lineage. |
| `previous_version` | Link -> Agent Summary Prompt |  | Link to the previous version of this summary prompt template. |
| `forked_from` | Link -> Agent Summary Prompt |  | If this summary prompt was forked from another, link to the original prompt. |
| `prompt_group` | Data |  | Shared identifier across all versions of the same summary prompt lineage. Auto-set on creation. |

## Agent Summary Prompt Category

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_summary_prompt_category/agent_summary_prompt_category.json`
- **Naming**: field:category_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `category_name` | Data | required | Category Name |
| `description` | Small Text |  | Description |
| `icon` | Data |  | Icon |
| `color` | Data |  | Hex color code for the category badge, e.g. #6366F1 |
| `parent_category` | Link -> Agent Summary Prompt Category |  | Optional parent category for hierarchical grouping. |

## Agent Tool (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_tool/agent_tool.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tool` | Link -> Agent Tool Function | required | Tool |
| `type` | Data |  | Type |
| `description` | Small Text |  | Description |

## Agent Tool Call

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_tool_call/agent_tool_call.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent_run` | Link -> Agent Run |  | Agent Run |
| `agent_procedure_run` | Link -> Agent Procedure Run |  | Telemetry linkage (I5): Agent Run -> Agent Procedure Run -> many Agent Tool Call. Set when this call happened inside a Procedure run's execution. |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `tool_args` | JSON |  | Tool Args |
| `tool_result` | JSON |  | Tool Result |
| `call_id` | Long Text |  | Call ID |
| `error_message` | Small Text |  | Error Message |
| `execution_kind` | Data |  | Execution Kind |
| `status` | Select -> Started, Queued, Completed, Failed |  | Status |
| `tool` | Data |  | Tool Name |
| `is_mcp_tool` | Check |  | Is MCP Tool |
| `mcp_server` | Link -> MCP Server |  | MCP Server |
| `execution_profile` | Link -> Execution Profile |  | Execution Profile that governed this code execution call. |
| `ssh_connection` | Link -> SSH Connection |  | SSH Connection |
| `execution_profile_snapshot` | JSON |  | Snapshot of the governing execution policy captured at call time so later edits do not change the audit meaning of this record. |
| `code_ref` | Data |  | Hash / artifact reference of the executed payload. Never stores the raw command or code inline. |
| `exit_status` | Select -> (blank), Ok, Timeout, OOM, Error, Killed |  | How the sandboxed execution terminated. |
| `resource_usage` | JSON |  | Measured resource usage for the run (cpu_s, wall_s, mem_mb_peak, output_bytes). |
| `limits_hit` | Check |  | Set when the execution hit one or more of its resource limits (wall/CPU/memory/output). |

## Agent Tool Confirmation

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_tool_confirmation/agent_tool_confirmation.json`
- **Naming**: ATC-.YYYY.-.#####

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `user` | Link -> User | required | Requesting User |
| `tool` | Data | required | Tool |
| `state` | Select -> pending, approved, denied, expired, executed, failed |  | State |
| `conversation` | Data |  | Conversation |
| `agent_run` | Data |  | Agent Run |
| `agent` | Data |  | Agent |
| `tool_call_id` | Data |  | Tool Call ID |
| `expires_at` | Datetime | required | Expires At |
| `args_hash` | Data | required | Canonical Args Hash |
| `summary` | Code |  | Summary |
| `redacted_args` | Code |  | Redacted Args |
| `raw_args` | Long Text |  | Raw Args (cleared after decision) |
| `decision` | Select -> (blank), Approved, Denied |  | Decision |
| `decided_by` | Link -> User |  | Decided By |
| `decided_at` | Datetime |  | Decided At |
| `result` | Long Text |  | Result |
| `error` | Small Text |  | Error |

## Agent Tool Function

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_tool_function/agent_tool_function.json`
- **Naming**: field:tool_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tool_name` | Data | required | Tool Name |
| `description` | Small Text | required | Description |
| `types` | Select -> (blank), Get Document, Get Multiple Documents, Get List, Create Document, Create Multiple Documents, Update Document, Update Multiple Documents, Delete Document, Delete Multiple Documents, Submit Document, Cancel Document, Get Amended Document, Custom Function, App Provided, Attach File to Document, Send Email, Get Report Result, Get Value, Set Value, GET, POST, Run Agent, Client Side Tool, Get Conversation Data, Set Conversation Data, Load Conversation Data, Perplexity Search, Code Execution, Save Memory Record, Search Memory Records, Get Memory Record, Archive Memory Record, Promote Memory to Knowledge |  | Types |
| `reference_doctype` | Link -> DocType |  | Reference DocType |
| `reference_report` | Link -> Report |  | Reference Report |
| `required_permission` | Select -> (blank), read, write, create, delete, submit, cancel |  | Permission level required to use this tool |
| `is_read_only` | Check |  | If checked, this tool does not modify data |
| `allowed_for_guest` | Check |  | If checked, Guest users can use this tool |
| `requires_confirmation` | Check |  | If checked, a gateway-originated run cannot execute this tool without an explicit confirmation |
| `parameters` | Table -> Agent Function Params |  | Parameters |
| `params` | JSON |  | Params JSON |
| `function_definition` | JSON |  | Function Definition |
| `function_path` | Data |  | Function Path |
| `pass_parameters_as_json` | Check |  | Pass parameters as JSON |
| `provider_app` | Data |  | Provider App |
| `service` | Data |  | Integration service key this tool belongs to (e.g. frappe_cloud) |
| `base_url` | Data |  | Optional base URL that will be prefixed to the URL provided by the agent |
| `http_headers` | Table -> Agent Tool HTTP Header |  | HTTP Headers |
| `agent` | Link -> Agent |  | Agent |
| `tool_type` | Link -> Agent Tool Type | required | Tool Type |
| `function_name` | Data |  | Function Name |
| `blocking` | Check |  | When checked, the agent waits (up to a fixed timeout) for the browser to report a result before continuing. Uncheck for fire-and-forget client-side tools where the agent should not wait for a result. |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |
| `required_roles` | Small Text |  | Comma or newline separated Role names. If set, only users holding at least one of these roles may use this tool (never allowed for Guest). Enforced when tools are loaded and again at call time. |
| `is_outbound` | Check |  | Tool sends data/messages outside the system. With no Required Roles it fails closed (System Manager only). |
| `confirmation_summary_path` | Data |  | Optional dotted path to fn(args, user) -> {action, recipient_count, template, channel, sample} used to build the confirmation card. Outbound tools whose recipient_count cannot be resolved are refused (fail closed). |
| `seed_snapshot` | Long Text |  | Seed Snapshot |

## Agent Tool HTTP Header (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_tool_http_header/agent_tool_http_header.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `key` | Data |  | Key |
| `value` | Password |  | Value |

## Agent Tool Type

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_tool_type/agent_tool_type.json`
- **Naming**: field:name1

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `name1` | Data | required | Name |

## Agent Trigger

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_trigger/agent_trigger.json`
- **Naming**: field:trigger_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `trigger_name` | Data | required | Trigger Name |
| `agent` | Link -> Agent | required | Agent |
| `trigger_type` | Select -> (blank), Schedule, Doc Event, Webhook, App Event, Manual |  | Trigger Type |
| `disabled` | Check |  | Disabled |
| `status` | Select -> (blank), Draft, Active, Disabled, Error |  | Status |
| `interval_count` | Int |  | Interval Count |
| `reference_doctype` | Link -> DocType |  | Reference Doctype |
| `doc_event` | Select -> (blank), before_insert, after_insert, validate, before_save, after_save, before_submit, on_submit, on_update, after_submit, on_cancel, before_rename, after_rename, on_trash, after_delete |  | Doc Event |
| `condition` | Code |  | Condition |
| `webhook_key` | Password |  | Webhook Key |
| `webhook_slug` | Data |  | Webhook Slug |
| `app_name` | Data |  | App Name |
| `event_name` | Data |  | Event Name |
| `last_execution` | Datetime |  | Last Execution |
| `next_execution` | Datetime |  | Next Execution |
| `metadata` | JSON |  | MetaData |
| `disabled_reason` | Small Text |  | Disabled Reason |
| `is_virtual` | Check |  | Is Virtual |
| `source_system` | Data |  | Source System |
| `scheduled_interval` | Select -> (blank), Hourly, Daily, Weekly, Monthly, Yearly |  | Scheduled Interval |
| `execution_mode` | Select -> Realtime, Batch |  | Batch mode submits the run to the provider's async batch queue instead of running it live: same-day (not instant) turnaround for roughly 50% lower token cost. |
| `prompt_field` | Select |  | Enter the fieldname from the Reference DocType that contains the user's instructions. |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |
| `file_attachments` | Table -> Agent Trigger Attachment |  | Fetch files from specific DocFields or Child Tables |

## Agent Trigger Attachment (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_trigger_attachment/agent_trigger_attachment.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `source_type` | Select -> DocField, Child Table Field | required | Source Type |
| `child_table` | Select |  | Child Table |
| `field_name` | Data | required | Attach Field Name |

## Agent User (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/agent_user/agent_user.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `user` | Link -> User |  | User |

## AI Model

- **Module**: Huf
- **Schema**: `huf/huf/doctype/ai_model/ai_model.json`
- **Naming**: field:model_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `provider` | Link -> AI Provider | required | Provider |
| `model_name` | Data | required | Model Name |
| `modalities` | Data |  | Select one or more supported modalities / tasks for this model. Used to filter model pickers (e.g. image generation, TTS, transcription, document OCR/vision). |
| `supports_reasoning` | Check |  | Check to force reasoning support on for this model (overriding automatic LiteLLM detection). |
| `is_latest_alias` | Check |  | Set by the seeded catalogue: this model name is a provider alias that always resolves to the provider's newest model of its family (e.g. gemini-flash-latest), rather than a pinned snapshot. |
| `reasoning_config_override` | Code |  | Optional JSON object to override reasoning capabilities (e.g. supports_thinking_blocks, supported_efforts). |
| `context_window` | Int |  | Maximum total tokens this model accepts. Seeded from LiteLLM's model-cost table where available; editable for custom or local models. Leave 0 to fall back to the LiteLLM lookup. |
| `max_output_tokens` | Int |  | Maximum completion tokens. Leave 0 to fall back to the LiteLLM lookup. |
| `use_custom_pricing` | Check |  | Check this to activate the custom prices below. When unchecked, LiteLLM's automatic pricing is used regardless of what is entered below. |
| `input_cost_per_1m_tokens` | Float |  | Cost in USD per 1 million prompt/input tokens. E.g. enter 2.50 for $2.50 per 1M tokens. Enter 0 for free/self-hosted models. |
| `output_cost_per_1m_tokens` | Float |  | Cost in USD per 1 million completion/output tokens. E.g. enter 10.00 for $10.00 per 1M tokens. |
| `cached_input_cost_per_1m_tokens` | Float |  | Optional. Cost for prompt cache reads (cache hits) in USD per 1M tokens. E.g. Anthropic charges $0.30/1M for cache reads vs $3.00/1M for regular input. Leave as 0 if not applicable. |
| `cached_input_write_cost_per_1m_tokens` | Float |  | Price of cache-creation (write) tokens. Several providers bill writes at a premium; without this, caching ROI is overstated. |
| `disable_ask_user` | Check |  | Force off the ask_user structured-question tool for agents using this model. |
| `disable_rich_elements` | Check |  | Force off chart/HTML/SVG/mermaid/media rich-element instructions for agents using this model. |
| `disable_document_artifacts` | Check |  | Force off document-artifact authoring/export/redline for agents using this model. |

## AI Provider

- **Module**: Huf
- **Schema**: `huf/huf/doctype/ai_provider/ai_provider.json`
- **Naming**: field:provider_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `provider_name` | Data | required | Provider Name |
| `api_key` | Password |  | API Key |
| `provider_brand` | Select -> openai, anthropic, google, openrouter, xai, groq, mistral, deepseek, perplexity, cohere, huggingface, elevenlabs, amazon-bedrock, azure, alibaba, togetherai, meta, ollama, lmstudio, fireworks-ai, cerebras, deepinfra, google-vertex, nvidia, moonshot, ai21, baseten, cloudflare-workers-ai, clarifai, nomic, replicate, sagemaker, stability-ai, vllm, watsonx, other | required | Provider Brand |
| `is_local_llm` | Check |  | Is Local LLM |
| `url` | Data |  | URL |
| `port` | Int |  | PORT |
| `api_base_url` | Data |  | e.g. http://host.docker.internal:11434 for Ollama, or https://api.moonshot.cn/v1 for Moonshot China |
| `timeout_seconds` | Int |  | Request timeout (seconds) for LLM calls to this provider. Falls back to 180 if unset. |

## Artifact

- **Module**: Huf
- **Schema**: `huf/huf/doctype/artifact/artifact.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data |  | Title |
| `artifact_type` | Select -> code, document, markdown, html, svg, mermaid, chart, jsx, video, image, web-preview, text, frappe-list, frappe-form, frappe-report | required | Artifact Type |
| `language` | Data |  | Language |
| `conversation` | Link -> Agent Conversation | required | Conversation |
| `message` | Link -> Agent Message |  | Source Message |
| `agent` | Link -> Agent |  | Agent |
| `message_index` | Int |  | Ordinal position of this artifact within its source message. Together with the message this identifies the artifact for idempotent re-parsing. |
| `content` | Code |  | Content |
| `content_hash` | Data |  | SHA-256 of the artifact content. Used to detect unchanged artifacts on message re-parse. |
| `size_bytes` | Int |  | Size (bytes) |

## Automation

- **Module**: Huf
- **Schema**: `huf/huf/doctype/automation/automation.json`
- **Naming**: field:automation_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `automation_name` | Data | required | Automation Name |
| `status` | Select -> Draft, Active, Paused, Error, Archived |  | Status |
| `disabled` | Check |  | Disabled |
| `description` | Small Text |  | Description |
| `target_type` | Select -> Agent, Agent Procedure |  | Target Type |
| `procedure` | Link -> Agent Procedure |  | The pinned Agent Procedure version this automation runs. Must be Testing or Active before the automation can be Active. |
| `agent` | Link -> Agent |  | Agent |
| `model_override` | Link -> AI Model |  | Optional AI Model to use for this automation instead of the Agent's default model. |
| `project` | Link -> HUF Project |  | Project |
| `run_as_user` | Link -> User |  | User the automation should run as. Defaults to the current user/system user if left blank. |
| `run_as_set_by` | Link -> User |  | User who last set Run As User. Fire-time impersonation is authorised against this user, not the owner. |
| `instruction` | Long Text |  | Instruction |
| `input_template` | Long Text |  | Optional template used to build the instruction/input sent to the agent at run time. |
| `source_system` | Data |  | Source System |
| `is_virtual` | Check |  | Is Virtual |
| `metadata` | JSON |  | MetaData |
| `conversation_mode` | Select -> New, Dedicated, No-UI |  | Conversation Mode |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `notify_user` | Check |  | Notify User |
| `last_run` | Link -> Agent Run |  | Last Run |
| `last_execution` | Datetime |  | Last Execution |
| `last_status` | Select -> (blank), Draft, Active, Paused, Error, Archived |  | Last Status |
| `next_execution` | Datetime |  | Next Execution |
| `total_runs` | Int |  | Total Runs |
| `last_error` | Long Text |  | Last Error |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |

## Automation Trigger

- **Module**: Huf
- **Schema**: `huf/huf/doctype/automation_trigger/automation_trigger.json`
- **Naming**: field:trigger_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `trigger_name` | Data | required | Trigger Name |
| `automation` | Link -> Automation | required | Automation |
| `status` | Select -> (blank), Draft, Active, Disabled, Error |  | Status |
| `disabled` | Check |  | Disabled |
| `trigger_type` | Select -> (blank), Schedule, Doc Event, Webhook, App Event, Manual |  | Trigger Type |
| `schedule_type` | Select -> (blank), Interval, Cron, Once |  | Schedule Type |
| `cron_expression` | Data |  | Cron Expression |
| `run_at` | Datetime |  | Run At |
| `scheduled_interval` | Select -> (blank), Hourly, Daily, Weekly, Monthly, Yearly |  | Legacy interval field, preserved for migration compatibility. |
| `timezone` | Data |  | Timezone |
| `start_at` | Datetime |  | Start At |
| `end_at` | Datetime |  | End At |
| `misfire_policy` | Select -> (blank), Skip, Run Immediately, Queue |  | Misfire Policy |
| `interval_count` | Int |  | Legacy interval count field, preserved for migration compatibility. |
| `execution_mode` | Select -> Realtime, Batch |  | Batch mode submits the run to the provider's async batch queue instead of running it live: same-day (not instant) turnaround for roughly 50% lower token cost. |
| `last_execution` | Datetime |  | Last Execution |
| `next_execution` | Datetime |  | Next Execution |
| `reference_doctype` | Link -> DocType |  | Reference Doctype |
| `doc_event` | Select -> (blank), before_insert, after_insert, validate, before_save, after_save, before_submit, on_submit, on_update, after_submit, on_cancel, before_rename, after_rename, on_trash, after_delete |  | Doc Event |
| `prompt_field` | Select |  | Enter the fieldname from the Reference DocType that contains the user's instructions. |
| `prompt_field_mode` | Select -> (blank), Supplement, Override |  | Prompt Field Mode |
| `condition` | Code |  | Condition |
| `file_attachments` | Table -> Automation Trigger Attachment |  | Fetch files from specific DocFields or Child Tables |
| `webhook_slug` | Data |  | Webhook Slug |
| `webhook_key` | Password |  | Webhook Key |
| `allowed_methods` | Select -> (blank), GET, POST, PUT, PATCH, DELETE, ANY |  | Allowed Methods |
| `auth_mode` | Select -> (blank), None, Webhook Key, Signature, Basic Auth, Bearer Token |  | Auth Mode |
| `signature_header` | Data |  | Signature Header |
| `secret` | Password |  | Secret |
| `response_mode` | Select -> (blank), Sync, Async |  | Response Mode |
| `app_name` | Data |  | App Name |
| `event_name` | Data |  | Event Name |
| `event_source` | Data |  | Event Source |
| `payload_mapping` | Code |  | Payload Mapping |
| `source_system` | Data |  | Source System |
| `metadata` | JSON |  | MetaData |
| `disabled_reason` | Small Text |  | Disabled Reason |
| `is_virtual` | Check |  | Is Virtual |

## Automation Trigger Attachment (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/automation_trigger_attachment/automation_trigger_attachment.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `source_type` | Select -> DocField, Child Table Field | required | Source Type |
| `child_table` | Select |  | Child Table |
| `field_name` | Data | required | Attach Field Name |

## Batch Job

- **Module**: Huf
- **Schema**: `huf/huf/doctype/batch_job/batch_job.json`
- **Naming**: format:BJ-{####}

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent` | Link -> Agent | required | Agent |
| `provider` | Select -> (blank), OpenAI, Anthropic, Gemini |  | Provider |
| `status` | Select -> (blank), Pending, Submitted, In Progress, Completed, Failed, Cancelled, Expired |  | Status |
| `provider_batch_id` | Data |  | Provider Batch ID |
| `request_count` | Int |  | Request Count |
| `submitted_at` | Datetime |  | Submitted At |
| `completed_at` | Datetime |  | Completed At |
| `result_summary` | JSON |  | Result Summary |
| `estimated_cost` | Float |  | Estimated Cost |
| `error_message` | Small Text |  | Error Message |
| `agent_trigger` | Link -> Agent Trigger |  | Agent Trigger |
| `automation_trigger` | Link -> Automation Trigger |  | Automation Trigger |

## Channel Consent

- **Module**: Huf
- **Schema**: `huf/huf/doctype/channel_consent/channel_consent.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `channel` | Select -> sms, email | required | Channel |
| `recipient` | Data | required | Normalized: digits-only phone for sms, lower-cased address for email. |
| `value` | Select -> opt_in, opt_out | required | Value |
| `scope` | Select -> marketing, all | required | opt_in always covers marketing. opt_out of 'all' (STOP) blocks every purpose; 'marketing' blocks only marketing. |
| `source` | Select -> inbound, import, api, manual, widget |  | Source |
| `detail` | Small Text |  | Detail |
| `attested_by` | Link -> User |  | Attested by |
| `attestation_note` | Small Text |  | Where and how the opt-in was collected. |
| `captured_at` | Datetime |  | Captured at |

## Channel Conversation

- **Module**: Huf
- **Schema**: `huf/huf/doctype/channel_conversation/channel_conversation.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `channel` | Select -> whatsapp, telegram, slack, teams | required | Channel |
| `contact_handle` | Data | required | Contact handle |
| `contact_name` | Data |  | Contact name |
| `contact` | Link -> Contact |  | Contact |
| `status` | Select -> ai, handed_off, closed | required | Status |
| `lead_doctype` | Link -> DocType |  | Lead / customer DocType |
| `lead_name` | Dynamic Link |  | Lead / customer |
| `handoff_doctype` | Link -> DocType |  | Handoff DocType |
| `handoff_name` | Dynamic Link |  | Handoff record |
| `solution` | Link -> Solution |  | Solution |
| `agent` | Link -> Agent |  | Agent |
| `last_inbound_at` | Datetime |  | Last inbound at |
| `last_outbound_at` | Datetime |  | Last outbound at |
| `last_message_preview` | Small Text |  | Last message |
| `message_count` | Int |  | Messages |

## Channel Embedded Signup Settings (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/channel_embedded_signup_settings/channel_embedded_signup_settings.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `enabled` | Check |  | Enabled |
| `mode` | Select -> direct, broker, broker_server | required | Mode |
| `facebook_app_id` | Data |  | Facebook App ID |
| `config_id` | Data |  | Embedded Signup Configuration ID |
| `graph_version` | Data |  | Graph API Version |
| `app_secret` | Password |  | Facebook App Secret |
| `broker_verify_token` | Password |  | Broker Webhook Verify Token |
| `broker_url` | Data |  | Broker URL |
| `tenant_id` | Data |  | Tenant ID |
| `broker_api_key` | Password |  | Broker API Key |
| `allowed_tenants` | Table -> Embedded Signup Tenant |  | Allowed Tenants |

## Channel Outbox

- **Module**: Huf
- **Schema**: `huf/huf/doctype/channel_outbox/channel_outbox.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `step_key` | Data | required | Step key |
| `status` | Select -> Queued, Sending, Retrying, Sent, Failed, Blocked |  | Status |
| `run_id` | Data |  | Run |
| `node_id` | Data |  | Node |
| `member_key` | Data |  | Member key |
| `gateway` | Link -> Gateway |  | Gateway |
| `channel` | Data |  | Channel |
| `category` | Data |  | Category |
| `template` | Data |  | Template |
| `language` | Data |  | Language |
| `recipient_ref` | Data |  | Recipient reference |
| `text_ref` | Small Text |  | Text reference |
| `token_names` | JSON |  | Token names |
| `header` | JSON |  | Header |
| `attempts` | Int |  | Attempts |
| `next_attempt_at` | Datetime |  | Next attempt at |
| `error_class` | Data |  | Error class |
| `error_code` | Data |  | Error code |
| `provider_message_id` | Data |  | Provider message id |
| `delivery_status` | Data |  | Delivery status |

## Channel Rate Card (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/channel_rate_card/channel_rate_card.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `currency` | Data |  | Currency of the rates below, as published in Meta's rate card for your billing currency. |
| `rows` | JSON |  | List of {market, category, rate, effective_from}. Fill only from Meta's official rate card. |

## Channel Reminder Log

- **Module**: Huf
- **Schema**: `huf/huf/doctype/channel_reminder_log/channel_reminder_log.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `recipient` | Data | required | Recipient |
| `kind` | Data | required | Kind |
| `reference_doctype` | Data |  | Reference DocType |
| `reference_name` | Data |  | Reference name |
| `sent_at` | Datetime | required | Sent at |

## Conversation Assignment

- **Module**: Huf
- **Schema**: `huf/huf/doctype/conversation_assignment/conversation_assignment.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `contact` | Data | required | Contact |
| `solution` | Link -> Solution | required | Solution |
| `expires_at` | Datetime |  | Expires at |
| `set_by` | Select -> rule, triage, handoff, referral |  | Set by |
| `source_binding` | Link -> Gateway Binding |  | Source binding |
| `triage_pending_until` | Datetime |  | Triage pending until |

## Conversation Pin

- **Module**: Huf
- **Schema**: `huf/huf/doctype/conversation_pin/conversation_pin.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `user` | Link -> User | required | User |
| `conversation` | Link -> Agent Conversation | required | Conversation |
| `pinned_at` | Datetime | required | Pinned At |

## Decision Call

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_call/decision_call.json`
- **Naming**: field:call_id

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `call_id` | Data | required | Call Id |
| `status` | Select -> success, unsupported, unavailable, authentication_failed, invalid_response, timeout, rate_limited, failed | required | Status |
| `surface` | Data | required | Surface |
| `policy` | Link -> Decision Policy |  | Policy |
| `policy_version` | Link -> Decision Policy Version |  | Policy Version |
| `policy_fingerprint` | Data |  | Policy Fingerprint |
| `decision_provider` | Link -> Decision Provider |  | Decision Provider |
| `decision_model` | Link -> Decision Model |  | Decision Model |
| `resolved_model` | Data |  | Resolved Model |
| `resolved_model_version` | Data |  | Resolved Model Version |
| `backend_adapter` | Data |  | Backend Adapter |
| `agent` | Link -> Agent |  | Agent |
| `agent_run` | Link -> Agent Run |  | Agent Run |
| `flow_run` | Link -> Agent Flow Run |  | Flow Run |
| `flow_node_id` | Data |  | Flow Node Id |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `mode` | Select -> Shadow, Enforce |  | Mode |
| `started_at` | Datetime |  | Started At |
| `ended_at` | Datetime |  | Ended At |
| `latency_ms` | Float |  | Latency Ms |
| `candidate_count` | Int |  | Candidate Count |
| `candidate_ids_json` | Code |  | Candidate Ids Json |
| `answer_json` | Code |  | Answer Json |
| `confidence` | Float |  | Confidence |
| `probabilities_json` | Code |  | Probabilities Json |
| `state_hash` | Data |  | State Hash |
| `state_snapshot` | Code |  | State Snapshot |
| `question_snapshot` | Code |  | Question Snapshot |
| `input_tokens` | Int |  | Input Tokens |
| `output_tokens` | Int |  | Output Tokens |
| `cost` | Float |  | Cost |
| `cost_source` | Data |  | Cost Source |
| `gate_result` | Data |  | Gate Result |
| `fallback_action` | Data |  | Fallback Action |
| `deployment_selection_source` | Data |  | Deployment Selection Source |
| `deployment_fallback_chain` | Code |  | Deployment Fallback Chain |
| `deployment_fallback_count` | Int |  | Deployment Fallback Count |
| `error_code` | Data |  | Error Code |
| `error_message` | Small Text |  | Error Message |

## Decision Deployment

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_deployment/decision_deployment.json`
- **Naming**: field:deployment_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `deployment_key` | Data | required | Deployment Key |
| `deployment_name` | Data | required | Deployment Name |
| `decision_model` | Link -> Decision Model | required | Canonical Decision Model |
| `provider` | Link -> Decision Provider | required | Decision Provider |
| `provider_model_id` | Data | required | Provider Model ID |
| `enabled` | Check |  | Enabled |
| `is_default_for_model` | Check |  | Default for Model |
| `priority` | Int |  | Priority |
| `supports_select` | Check |  | Supports Select |
| `supports_judge` | Check |  | Supports Judge |
| `supports_score` | Check |  | Supports Score |
| `supports_parallel_questions` | Check |  | Supports Parallel Questions |
| `supports_probabilities` | Check |  | Supports Probabilities |
| `supports_confidence` | Check |  | Supports Confidence |
| `input_modalities` | Data |  | JSON array of modality keys. |
| `context_limit_override` | Int |  | Context Limit Override |
| `state_limit_override` | Int |  | State Limit Override |
| `pricing_override` | Code |  | Pricing Override |
| `input_price_per_million` | Float |  | Input Price / Million |
| `output_price_per_million` | Float |  | Output Price / Million |
| `provider_rate_limits_json` | Code |  | Provider Rate Limits |
| `provider_metadata_json` | Code |  | Provider Metadata |
| `health_status` | Data |  | Health Status |
| `last_healthcheck` | Data |  | Last Healthcheck |

## Decision Model

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_model/decision_model.json`
- **Naming**: field:model_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `model_key` | Data | required | Model Key |
| `model_name` | Data | required | Model Name |
| `family` | Link -> Decision Model Family | required | Family |
| `canonical_version` | Data | required | Canonical Version |
| `display_name` | Data |  | Display Name |
| `enabled` | Check |  | Enabled |
| `capabilities_json` | Code |  | Capabilities |
| `context_limit` | Int |  | Context Limit |
| `state_limit` | Int |  | State Limit |
| `metadata_json` | Code |  | Metadata |

## Decision Model Class

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_model_class/decision_model_class.json`
- **Naming**: field:class_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `class_key` | Data | required | Class Key |
| `class_name` | Data | required | Class Name |
| `description` | Small Text |  | Description |
| `enabled` | Check |  | Enabled |
| `default_capability_schema` | Code |  | Default Capability Schema |
| `metadata_json` | Code |  | Metadata |

## Decision Model Family

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_model_family/decision_model_family.json`
- **Naming**: field:family_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `family_key` | Data | required | Family Key |
| `family_name` | Data | required | Family Name |
| `model_class` | Link -> Decision Model Class | required | Model Class |
| `developer` | Data |  | Developer |
| `description` | Small Text |  | Description |
| `enabled` | Check |  | Enabled |
| `default_capabilities_json` | Code |  | Default Capabilities |
| `documentation_url` | Data |  | Documentation URL |
| `metadata_json` | Code |  | Metadata |

## Decision Policy

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_policy/decision_policy.json`
- **Naming**: field:policy_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `policy_name` | Data | required | Policy Name |
| `purpose` | Select -> Generic, Flow Routing, Model Routing, Agent Routing, Tool Selection, Skill Selection, Procedure Selection, RAG Filtering, Context Relevance, Input Guardrail, Output Guardrail, Output Verification | required | Purpose |
| `default_model` | Link -> Decision Model |  | Default Model |
| `description` | Small Text |  | Description |
| `enabled` | Check |  | Enabled |
| `current_version` | Link -> Decision Policy Version |  | Current Version |
| `definition_json` | Code |  | Definition |
| `schema_version` | Data |  | Schema Version |
| `fingerprint` | Data |  | Fingerprint |

## Decision Policy Version

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_policy_version/decision_policy_version.json`
- **Naming**: field:version_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `version_key` | Data | required | Version Key |
| `policy` | Link -> Decision Policy | required | Policy |
| `version_number` | Int | required | Version Number |
| `status` | Select -> Draft, Published, Retired | required | Status |
| `definition_json` | Code | required | Definition Json |
| `schema_version` | Data | required | Schema Version |
| `fingerprint` | Data | required | Fingerprint |
| `default_model` | Link -> Decision Model |  | Default Model |
| `published_at` | Datetime |  | Published At |
| `metadata_json` | Code |  | Metadata Json |

## Decision Provider

- **Module**: Huf
- **Schema**: `huf/huf/doctype/decision_provider/decision_provider.json`
- **Naming**: field:provider_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `provider_key` | Data | required | Provider Key |
| `provider_name` | Data | required | Provider Name |
| `adapter_id` | Data | required | Stable installed-app hook ID; never a Python import path. |
| `enabled` | Check |  | Enabled |
| `is_local` | Check |  | Local Provider |
| `api_base_url` | Data |  | API Base URL |
| `api_key` | Password |  | API Key |
| `timeout_seconds` | Int |  | Timeout (seconds) |
| `max_retries` | Int |  | Max Retries |
| `configuration_json` | Code |  | Configuration |

## Desktop Remote Audit

- **Module**: Huf
- **Schema**: `huf/huf/doctype/desktop_remote_audit/desktop_remote_audit.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `user` | Link -> User |  | User |
| `device_id` | Data |  | Device ID |
| `action` | Data |  | Action |
| `outcome` | Data |  | Outcome |
| `origin` | Data |  | Origin |
| `conversation` | Data |  | Conversation |
| `agent` | Data |  | Agent |
| `detail` | Small Text |  | Detail |
| `ip_address` | Data |  | IP address |

## Elevenlabs Settings (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/elevenlabs_settings/elevenlabs_settings.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent_id` | Data |  | Deprecated: this global Agent ID is only used by the legacy get_signed_url/get_agent_id endpoints. The current voice system configures ElevenLabs Agent ID per-Agent (Agent > Voice tab > voice_config), not here. |
| `provider` | Link -> AI Provider |  | Provider |
| `webhook_secret` | Password |  | webhook_secret |

## Embedded Signup Audit

- **Module**: Huf
- **Schema**: `huf/huf/doctype/embedded_signup_audit/embedded_signup_audit.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tenant_id` | Data |  | Tenant ID |
| `outcome` | Select -> Success, Rejected, Failed, Forwarded, Dropped |  | Outcome |
| `reason` | Data |  | Reason |
| `waba_id` | Data |  | WABA ID |
| `ip_address` | Data |  | IP Address |

## Embedded Signup Tenant (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/embedded_signup_tenant/embedded_signup_tenant.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tenant_id` | Data | required | Tenant ID |
| `enabled` | Check |  | Enabled |
| `site_url` | Data |  | Site URL |
| `api_key_hash` | Data |  | API Key Hash (SHA-256) |

## Embedded Signup WABA

- **Module**: Huf
- **Schema**: `huf/huf/doctype/embedded_signup_waba/embedded_signup_waba.json`
- **Naming**: field:waba_id

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tenant_id` | Data | required | Tenant ID |
| `waba_id` | Data | required | WABA ID |
| `phone_number_id` | Data |  | Phone Number ID |
| `callback_url` | Data |  | Tenant Webhook Callback URL |

## Event Alias

- **Module**: Huf
- **Schema**: `huf/huf/doctype/event_alias/event_alias.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `app` | Data | required | The app that owns this event, for example the app's technical name. Used to group events in pickers. |
| `key` | Data | required | Short code for the event, unique within the app (letters, numbers, dots, underscores). Automations match on app and key, so avoid renaming it. |
| `label` | Data | required | The plain-language name people see when choosing this event, for example Customer purchase. |
| `status` | Select -> Active, Deprecated |  | Active events fire automations. Deprecated events still fire, with a warning, until you move automations to the replacement. |
| `version` | Int |  | Goes up by one when a source is removed, so older automations can be spotted. Adding things keeps the version. |
| `replaced_by` | Link -> Event Alias |  | Set when this event is deprecated: the event automations should use instead. |
| `description` | Small Text |  | What happens in the business when this event fires, in one or two sentences. |
| `payload_schema` | JSON |  | Describes the data sent with the event (field name to description). Shown to people building automations. |
| `pii_fields` | JSON |  | List of payload field names that contain personal data, so they can be hidden from logs. |
| `sources` | Table -> Event Alias Source |  | Document changes that fire this event. Leave empty if an app fires it directly. |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |
| `seed_snapshot` | Long Text |  | Seed Snapshot |

## Event Alias Source (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/event_alias_source/event_alias_source.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `enabled` | Check |  | Untick to pause this source without deleting it. |
| `reference_doctype` | Link -> DocType | required | The kind of document whose change fires this event, for example Sales Invoice. |
| `doc_event` | Select -> after_insert, on_update, on_submit, on_cancel, on_trash, after_delete | required | The moment in the document's life that fires the event. Runs after the change is saved for good. |
| `condition` | Small Text |  | Optional rule using the document as doc, for example doc.grand_total > 1000. Leave empty to fire every time. |
| `payload_mapping` | JSON |  | Maps each payload field to an expression on doc, for example {"customer": "doc.customer"}. Leave empty to send the document type and name only. |
| `dedupe_key` | Small Text |  | Expression that identifies one real occurrence, for example doc.name. The event fires once per value within a short window. Leave empty to use the document type, name and event. |

## Execution Profile

- **Module**: Huf
- **Schema**: `huf/huf/doctype/execution_profile/execution_profile.json`
- **Naming**: field:profile_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `profile_name` | Data | required | A unique, human-readable name for this execution profile. |
| `is_builtin` | Check |  | If checked, this is a built-in profile shipped with Huf. Built-in profiles are reused across agents and snapshotted at execution time. |
| `disabled` | Check |  | If checked, this profile is disabled and cannot be used for new executions. |
| `approval_mode` | Select -> Auto Approve, Ask Every Time, Never Allow |  | How executions under this profile are approved. 'Ask Every Time' creates an Agent Execution Approval record and pauses the tool call until approved. |
| `filesystem_policy` | Select -> None, Scratch Only, Shared Directory |  | Filesystem access granted to the sandboxed interpreter. |
| `network_policy` | Link -> Network Access Policy |  | Optional network egress allowlist applied to the sandbox broker's http.request capability. |
| `allowed_modules` | JSON |  | List of stdlib/library module names the sandboxed interpreter is allowed to import. |
| `max_wall_time_s` | Int |  | Maximum wall-clock time (seconds) a single execution may run. |
| `max_cpu_seconds` | Int |  | Maximum CPU time (seconds) a single execution may consume. |
| `max_memory_mb` | Int |  | Maximum memory (MB) the sandboxed interpreter may allocate. |
| `max_output_bytes` | Int |  | Maximum combined stdout/stderr size (bytes) captured from an execution. |
| `permissions` | Table -> Execution Profile Permission |  | Capabilities the sandbox broker is allowed to invoke back into Frappe under the acting user's permissions. |

## Execution Profile Permission (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/execution_profile_permission/execution_profile_permission.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `capability` | Data | required | Dot-string capability this profile grants to the sandbox broker, e.g. doc.read, doc.create, email.send, http.request. |
| `reference_doctype` | Link -> DocType |  | Optional DocType scope for the capability (e.g. limit doc.read to a specific DocType). |
| `is_read_only` | Check |  | If checked, this capability only permits read operations. |

## Flow Definition

- **Module**: Huf
- **Schema**: `huf/huf/doctype/flow_definition/flow_definition.json`
- **Naming**: field:flow_id

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `flow_id` | Data | required | Flow ID |
| `flow_name` | Data | required | Flow Name |
| `description` | Small Text |  | Description |
| `category` | Data |  | Category |
| `status` | Select -> Draft, Active, Archived |  | Status |
| `live_send` | Check |  | Off: sends are previewed, nothing goes out. Turned off again on every republish. |
| `version` | Int |  | Version |
| `schema_version` | Data |  | Schema Version |
| `definition_json` | JSON | required | Holds the webhook secret, so only people who may change flows can read it here; everyone else gets it from get_flow_definition with the secret hidden. |
| `is_system` | Check |  | Is System |
| `updated_by` | Link -> User |  | Updated By |
| `updated_at` | Datetime |  | Updated At |
| `auto_convert_to_procedure` | Check |  | On save, if this Flow contains no agent.run / router.llm / human.approval node, create (or refresh) a Draft Agent Procedure compiled from it. Never activates or binds anything automatically — see Agent Procedure Binding to enable it for an Agent. |
| `converted_procedure` | Link -> Agent Procedure |  | Draft Procedure |
| `conversion_note` | Small Text |  | Conversion Note |
| `solution` | Link -> Solution |  | Solution |
| `owner_app` | Data |  | The app that created this flow through its server. Set once by the server; empty for Huf flows. |

## Flow Member State

- **Module**: Huf
- **Schema**: `huf/huf/doctype/flow_member_state/flow_member_state.json`
- **Naming**: By script

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `flow` | Link -> Flow Definition | required | Flow |
| `member_key` | Data | required | Member |
| `entry_window` | Data |  | Entry Window |
| `status` | Select -> Active, Waiting, Completed, Exited |  | Status |
| `current_node_id` | Data |  | Current Step |
| `active_flow_run` | Link -> Agent Flow Run |  | Active Run |
| `entered_at` | Datetime |  | Entered At |
| `last_event_at` | Datetime |  | Last Event At |
| `completed_at` | Datetime |  | Completed At |
| `run_count` | Int |  | Runs |
| `vars_json` | JSON |  | Variables |
| `history_json` | JSON |  | History |

## Flow Send Counter

- **Module**: Huf
- **Schema**: `huf/huf/doctype/flow_send_counter/flow_send_counter.json`
- **Naming**: By script

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `member_key` | Data | required | Member |
| `channel` | Data | required | Channel |
| `window_seconds` | Int | required | Window Length (seconds) |
| `window_start` | Datetime | required | Window Start (UTC) |
| `count` | Int |  | Sends |

## Flow State

- **Module**: Huf
- **Schema**: `huf/huf/doctype/flow_state/flow_state.json`
- **Naming**: By script

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `flow_id` | Data | required | Flow |
| `state_key` | Data | required | Key |
| `expires_at` | Datetime |  | Expires At |
| `value_json` | Long Text |  | Value (JSON) |

## Frappe Cloud Cached Bench (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/frappe_cloud_cached_bench/frappe_cloud_cached_bench.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `bench_name` | Data | required | Bench Name |
| `app_version` | Data |  | App Version |

## Frappe Cloud Cached Site (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/frappe_cloud_cached_site/frappe_cloud_cached_site.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `site_name` | Data | required | Site Name |
| `bench` | Data |  | Bench |

## Gateway

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway/gateway.json`
- **Naming**: field:gateway_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway_name` | Data | required | Gateway name |
| `provider` | Select -> WhatsApp, Messenger, Instagram, Telegram, Slack, Email, Google Chat, Microsoft Teams, SMS | required | Channel |
| `is_enabled` | Check |  | Enabled |
| `integration_settings` | Link -> Integration Settings |  | Existing integration that owns this channel's credentials. VK and WeCom gateways require it; use its Password credential rows for the adapter's documented keys. |
| `phone_number_id` | Data |  | Derived from the connected integration's phone_number_id credential. At most one enabled WhatsApp gateway may use a given phone number ID. |
| `whatsapp_account` | Link -> WhatsApp Account |  | Optional. A frappe_whatsapp WhatsApp Account whose phone ID must equal this gateway's phone number ID. When set and frappe_whatsapp is installed, replies are sent through it; otherwise Huf calls the Meta Cloud API directly with the connected integration's credentials. |
| `agent_allow_proactive` | Check |  | Lets this gateway's agents send free-form messages to numbers with no open 24-hour window. Off by default. |
| `agent_allow_template_management` | Check |  | Lets this gateway's agents save template drafts for human approval. Off by default. |
| `agent_auto_submit_templates` | Check |  | Agent-created templates are submitted to Meta without human approval. Off by default. |
| `agent_recipient_scope` | Select -> Current contact, Allow-list, Approved contacts, Any number |  | Who this gateway's agents may message. Current contact: only the person in the conversation (default, safest). Allow-list: also the numbers below. Approved contacts: also any Approved sender in this gateway's access list. Any number: no recipient limit (use only for trusted agents). |
| `agent_recipient_allowlist` | Small Text |  | Chat IDs or @usernames agents may message besides the current contact (Telegram), or phone numbers (WhatsApp), one per line or comma separated. |
| `agent_send_cap_per_run` | Int |  | Most messages one agent run may send. 0 means no limit. |
| `agent_send_cap_per_day` | Int |  | Most messages this gateway's agents may send in any rolling 24 hours. 0 means no limit. |
| `fallback_template` | Data |  | Optional. Name of an approved WhatsApp template (no variables) sent when a reply is due but the 24-hour customer-service window is closed. If empty, such replies fail with a clear error. |
| `fallback_template_language` | Data |  | Language code of the fallback template (for example en_US). In connector mode the language of the matching WhatsApp Templates row is used when found. |
| `fallback_template_params` | Small Text |  | Optional JSON list (or {name: value} map for named variables) of values for the fallback template's body variables, for example ["{{contact_name}}", "Acme"]. {{contact_name}} becomes the contact's WhatsApp profile name (or "there"). Empty fills every variable with the contact name. |
| `preview_url` | Select -> Default (off), On, Off |  | Link previews in text replies. Default sends no preview. Applies identically with and without frappe_whatsapp. |
| `voice_reply_mode` | Select -> Off, Voice only, Text and voice |  | When the customer sends a voice note, answer with a voice note (the agent's text-to-speech model). Replies longer than 1500 characters, or any failure, are sent as text instead. |
| `typing_indicator` | Check |  | Mark the customer's message as read and show the typing indicator while the agent works (best effort). |
| `telegram_streaming` | Check |  | Show the agent's reply as it is written in private chats, instead of sending it all at the end. This switch alone decides; there is no site-wide override. |
| `telegram_parse_mode` | Select -> Plain, HTML, MarkdownV2 |  | How reply text is formatted in Telegram. HTML is the safest choice. Plain sends no formatting. |
| `telegram_protect_content` | Check |  | Stop recipients from forwarding or saving the messages this bot sends. |
| `telegram_silent_replies` | Check |  | Send replies without a notification sound. |
| `telegram_business_policy` | Select -> Ignore, Observe, Draft, Reply |  | What the agent does with messages from customers who write to your connected Telegram Business account. Ignore: nothing. Observe: read only. Draft: prepare a reply for you to approve. Reply: answer directly. |
| `telegram_join_policy` | Select -> Queue, Decline, Agent |  | What happens when someone asks to join a group this bot manages. Queue: wait for an admin. Decline: reject. Agent: let the default agent decide. |
| `telegram_inline_feedback_enabled` | Check |  | Tick after sending /setinlinefeedback to BotFather and choosing Enabled. Without it, the inline answer button reads 'Tap to get the answer'. |
| `telegram_web_access_enabled` | Check |  | Let people who linked their Telegram account to a Huf user open Huf from this bot and be signed in with one tap. They skip the password and two-factor prompts. Only the routes listed below are opened. Opening a page can sign the person out of their other browser session, depending on the site's simultaneous-session setting. |
| `telegram_web_allowed_paths` | Small Text |  | One route prefix per line, for example /huf. Telegram sign-in can only navigate to these routes. This limits page navigation, not data: API access covers whatever the person's Huf permissions allow within the guard's rules. Leave empty to refuse all. |
| `telegram_web_session_hours` | Int |  | How long a Telegram sign-in lasts, in hours (1 to 720). |
| `telegram_web_allow_privileged` | Check |  | WARNING: lets users with the System Manager or Administrator role sign in through Telegram without a password or two-factor check. Anyone who controls that Telegram account gets full administrative access. Only use this on local or non-sensitive environments. |
| `telegram_web_allow_writes` | Check |  | When off, Telegram sign-ins are read-only: no changes through the guard's allowed methods (viewing may still record view logs or prepared reports). When on, the guard blocks only a fixed list of sensitive areas (users, roles, permissions, settings, scripts, gateways, bindings, API keys) and everything else the person's permissions allow is possible. Changes apply within 30 seconds, including to sessions that are already open. |
| `telegram_web_extra_read_methods` | Small Text |  | One /api/method name per line that read-only Telegram sign-ins may also call. |
| `telegram_inline_enabled` | Check |  | Let people use this bot from any chat by typing its name, without adding it to the chat. |
| `telegram_test_environment` | Check |  | Only for Telegram's separate test servers (bots created in the Telegram test environment). Leave off for normal bots; a normal bot token will not work when this is on. |
| `telegram_agent_allow_group_admin` | Check |  | Agents can pin, ban, mute and manage members and topics where the bot is an admin. |
| `telegram_agent_allow_business` | Check |  | Let this gateway's agents act on connected Telegram Business chats. |
| `telegram_agent_allow_profile` | Check |  | Let this gateway's agents change the bot's name, description, commands and menu button. |
| `telegram_bot_allowlist` | Small Text |  | Other bots this bot may talk to: numeric Telegram bot IDs (not usernames, which can change), one per line or comma separated. Leave empty to ignore all bots. |
| `telegram_bot_max_hops` | Int |  | Most consecutive messages from allowed bots in a chat before this bot stops answering. A message from a person resets the count (1 to 20). |
| `telegram_bot_rate_cap` | Int |  | Most messages accepted from one allowed bot in one chat per minute (1 to 1000). |
| `telegram_welcome_template` | Link -> Telegram Message Template |  | Template sent to people who start a chat or join a group this bot manages. |
| `telegram_welcome_cooldown_seconds` | Int |  | Minimum seconds before the same person is welcomed again in the same group. |
| `telegram_guard_captcha` | Select -> Off, Arithmetic, Emoji |  | Verify join requests that use Guard mode on the Huf verification page: Arithmetic or Emoji challenge. Off sends no challenge. This field alone decides; there is no site-wide override. |
| `telegram_guard_question_text` | Small Text |  | Optional custom prompt shown on the verification page. |
| `error_reply_text` | Small Text |  | Optional plain text sent to the customer when the agent run fails (at most once per sender per 10 minutes). Empty means send nothing. Takes precedence over the fallback_reply_text credential row. |
| `retry_max_attempts` | Int |  | Maximum send attempts (1 to 10) for a reply that hits a temporary error (rate limit, 5xx, timeout). The agent is never rerun. 0 also means the default of 4. |
| `execution_user` | Link -> User |  | The least-privileged Huf user used when this gateway starts an Agent or Flow. Never use Administrator. |
| `description` | Small Text |  | What this gateway is for |
| `calling_enabled` | Check |  | Unknown callers are always rejected. Only approved senders are answered. |
| `call_greeting_audio` | Attach |  | Opus/ogg, under 60 seconds. This audio starts with an announcement that the caller is speaking to an automated assistant. |
| `call_reply_audio` | Attach |  | Reply audio (optional) |
| `call_closing_audio` | Attach |  | Closing audio (optional) |
| `call_max_seconds` | Int |  | Maximum call length (seconds) |
| `direct_policy` | Select -> Disabled, Pairing, Allow list, Open |  | Direct messages are denied unless an approved Gateway Access Entry matches. Pairing creates a pending request but never executes the triggering message. |
| `open_direct_ack` | Check |  | Required to open a WhatsApp number to the public. Anyone who messages the number starts a conversation and its replies cost you. Keep the per-sender limit on; people can still opt out with STOP. |
| `room_policy` | Select -> Disabled, Allow list, Open |  | Rooms/channels are denied unless an approved room access entry matches. |
| `room_sender_policy` | Select -> Allow list, Open |  | Applies after room admission. Direct-message pairing never grants room access. |
| `mention_required` | Check |  | Require mention in rooms |
| `pairing_ttl_minutes` | Int |  | Pairing request expiry (minutes) |
| `pairing_reply_enabled` | Check |  | Reply to unknown senders with their pairing code so they know how to get approved. Replies are capped by the daily limit; the pending Gateway Access Entry is created either way. |
| `pairing_pending_limit` | Int |  | Maximum Pending pairing requests per gateway. New strangers are ignored while the queue is full. 0 turns the cap off. |
| `pairing_reply_daily_limit` | Int |  | Maximum pairing code replies sent per day. The pending entry is still created when the cap is reached. 0 means no replies. |
| `inbound_sender_limit` | Int |  | Messages accepted per sender per 10 minutes. Extra messages are rejected (sender_rate_limited). 0 turns the limit off. |
| `opt_out_keywords` | Small Text |  | One keyword per line. A message that is exactly one of these (ignoring case and punctuation) opts the sender out. |
| `opt_in_keywords` | Small Text |  | One keyword per line. Restores a sender who opted out. |
| `opt_out_reply_text` | Small Text |  | Sent once when a sender opts out. |
| `default_target_type` | Select -> (blank), Agent, Flow |  | When no route matches, send to |
| `default_agent` | Link -> Agent |  | Default agent |
| `default_flow` | Link -> Flow Definition |  | Default flow |
| `last_event_at` | Datetime |  | Last event |
| `unmapped_policy` | Select -> Ask to link account, Use service user |  | What happens when a Slack person has not been linked to a Huf user. "Ask to link account" replies with a one-time link so they can connect their account. "Use service user" runs them as the gateway's Run as user. |
| `private_reply_policy` | Select -> Reply where asked, Private when marked sensitive, Always private |  | Where Slack answers go when someone asks in a channel. "Reply where asked" answers in the same place. "Private when marked sensitive" sends answers the agent marked sensitive as a direct message to the asker. "Always private" sends every channel answer as a direct message. Direct messages are unaffected. Needs the im:write Slack permission. |
| `show_feedback_buttons` | Check |  | After the assistant answers in Slack, post a small thumbs up / thumbs down question in the same thread. |
| `last_error` | Small Text |  | Last error |
| `last_signature_failure_at` | Datetime |  | Last signature failure |
| `last_verify_ok_at` | Datetime |  | Last webhook verification |
| `connection_state` | Select -> Connected, Degraded, Disconnected |  | Connection |
| `wa_messaging_limit_tier` | Data |  | Messaging limit tier |
| `wa_quality_rating` | Data |  | Quality rating |
| `wa_display_phone_number` | Data |  | Display phone number |
| `wa_health_checked_at` | Datetime |  | Health checked at |
| `wa_health_error` | Small Text |  | Health fetch error |
| `connection_reason` | Small Text |  | Connection note |
| `whatsapp_business_account_id` | Data |  | WhatsApp Business Account id. Used when no WhatsApp Account is linked (direct mode) so Meta account_update events can set the connection state. A linked account's business_id takes precedence. |
| `pin_ttl_hours` | Int |  | How long a routed chat stays with its solution. |
| `keyword_beats_pin` | Check |  | A keyword match overrides the pinned solution. |
| `run_as_user` | Link -> User |  | Run as user |
| `run_as_role_profile` | Link -> Role Profile |  | Run as role profile |
| `business_hours_enabled` | Check |  | Business hours enabled |
| `business_hours` | Table -> Gateway Business Hour |  | Business hours |
| `holidays` | Table -> Gateway Holiday |  | Dates when business hours are closed, regardless of the weekly schedule. |
| `holiday_list` | Data |  | Optional. Name of an ERPNext/HRMS Holiday List whose dates also close business hours. Ignored when that DocType is not installed. |
| `after_hours_mode` | Select -> agent_24_7, away_message, away_template |  | After hours mode |
| `away_message` | Small Text |  | Away message |
| `away_template` | Data |  | Away template |
| `handoff_target` | Select -> none, helpdesk, crm |  | Handoff target |
| `handoff_message` | Small Text |  | Handoff message |
| `routing_rules` | Table -> Gateway Routing Rule |  | Routing rules |
| `catalog_id` | Data |  | Meta Commerce catalog id (WhatsApp commerce). ERPNext Items sync to this catalog. |
| `payment_provider` | Select -> none, erpnext, razorpay, stripe |  | How payment links are created for WhatsApp orders. Credentials come from the connected integration (razorpay_key_id, razorpay_key_secret, razorpay_webhook_secret, stripe_secret_key, stripe_webhook_secret) or site config. |
| `order_confirmed_template` | Data |  | Utility template sent when an order is paid. Empty: free text inside the 24h window. |
| `cart_recovery_hours` | Int |  | Send one cart_reminder template for Draft orders still unpaid after this many hours. 0 = off. |
| `lms_reminder_template` | Data |  | Approved WhatsApp template for LMS lesson reminders. Body variable 1 = course title. Empty = no reminders from this gateway. |

## Gateway Access Entry

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_access_entry/gateway_access_entry.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `entry_type` | Select -> Sender, Room | required | Applies to |
| `provider` | Data | required | Provider |
| `external_id` | Data | required | Canonical provider ID |
| `pairing_code` | Data |  | PAIR-XXXXXXXX. Unique among Pending entries of the same gateway. |
| `state` | Select -> Pending, Approved, Revoked, Blocked, Opted out, Expired | required | State |
| `expires_at` | Datetime |  | Expires at |
| `display_label` | Data |  | Display label |
| `approved_by` | Link -> User |  | Approved by |
| `approved_at` | Datetime |  | Approved at |
| `revoked_at` | Datetime |  | Revoked at |
| `revoked_by` | Link -> User |  | Revoked by |
| `notes` | Small Text |  | Notes |
| `previous_state` | Data |  | State before opt-out |
| `pairing_sent_at` | Datetime |  | Pairing message sent at |

## Gateway Action Session

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_action_session/gateway_action_session.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `kind` | Data | required | Kind |
| `state` | Select -> Pending, Consumed, Expired, Cancelled | required | State |
| `expires_at` | Datetime | required | Expires at |
| `intended_user` | Link -> User |  | Intended user |
| `intended_slack_user` | Data |  | Intended Slack user |
| `channel` | Data |  | Channel |
| `message_ts` | Data |  | Message ts |
| `payload` | JSON |  | Payload |
| `consumed_by` | Link -> User |  | Consumed by |
| `consumed_at` | Datetime |  | Consumed at |

## Gateway Binding

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_binding/gateway_binding.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `priority` | Int | required | Priority |
| `is_enabled` | Check |  | Enabled |
| `match_type` | Select -> Any conversation, Direct message, Room or channel, Thread, Sender, Keyword, Ad or link tag, Catch-all | required | When a message comes from |
| `match_value` | Data |  | Provider identifier to match. Leave blank only for Any conversation. |
| `target_type` | Select -> Agent, Flow, Triage | required | Target |
| `agent` | Link -> Agent |  | Agent |
| `flow` | Link -> Flow Definition |  | Flow |
| `description` | Small Text |  | What this route does |
| `solution` | Link -> Solution |  | Solution |
| `cap_per_day` | Int |  | Daily send cap for this route. Can only tighten the gateway cap. |
| `scope_override` | Select -> (blank), Only approved contacts, Allow list |  | Recipient scope |
| `allow_first_message` | Check |  | Allow first message |

## Gateway Business Hour (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_business_hour/gateway_business_hour.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `weekday` | Select -> Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, Sunday | required | Weekday |
| `start_time` | Time | required | Start time |
| `end_time` | Time | required | End time |

## Gateway Consent

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_consent/gateway_consent.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `sender_id` | Data | required | Sender (wa_id or user id) |
| `category` | Select -> marketing_messages, template_outreach | required | Category |
| `value` | Select -> stop, resume | required | Value |
| `source` | Select -> user_preferences, inbound, import, api, manual, widget |  | Source |
| `detail` | Small Text |  | Detail |
| `changed_at` | Datetime |  | Changed at |
| `meta_timestamp` | Int |  | Meta event time (epoch seconds); orders preferences and dedupes redeliveries. |
| `attested_by` | Link -> User |  | User who attested the opt-in (import and API sources). |
| `attestation_note` | Small Text |  | Where and how the opt-in was collected. |
| `captured_at` | Datetime |  | Captured at |

## Gateway Event

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_event/gateway_event.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `idempotency_key` | Data | required | Idempotency key |
| `provider_event_id` | Data |  | Provider event ID |
| `status` | Select -> Received, Recorded, Rejected, Unrouted, Queued, Running, Replying, Succeeded, Failed |  | Status |
| `received_at` | Datetime |  | Received at |
| `verified_sender` | Check |  | Sender verified |
| `sender_id` | Data |  | Sender |
| `conversation_id` | Data |  | Provider conversation |
| `thread_id` | Data |  | Provider thread |
| `message_text` | Small Text |  | Message |
| `binding` | Link -> Gateway Binding |  | Matched route |
| `target_type` | Select -> Agent, Flow |  | Target type |
| `target_agent` | Link -> Agent |  | Target agent |
| `target_flow` | Link -> Flow Definition |  | Target flow |
| `agent_run` | Link -> Agent Run |  | Agent run |
| `flow_run` | Link -> Agent Flow Run |  | Flow run |
| `reply_message_id` | Data |  | Reply message ID |
| `reply_status` | Data |  | Reply status |
| `delivery_error_code` | Data |  | Delivery error code |
| `delivery_error` | Small Text |  | Delivery error |
| `raw_payload` | JSON |  | Provider payload |
| `error_message` | Small Text |  | Error |
| `recovery_attempts` | Int |  | Recovery attempts |
| `retry_deadline` | Datetime |  | Retry deadline |
| `solution` | Link -> Solution |  | Solution |
| `channel_conversation` | Link -> Channel Conversation |  | Channel conversation |

## Gateway Holiday (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_holiday/gateway_holiday.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `holiday_date` | Date | required | Date |
| `description` | Data |  | Description |

## Gateway Identity Link

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_identity_link/gateway_identity_link.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `provider` | Data |  | Provider |
| `team_id` | Data | required | Workspace (team) ID |
| `external_id` | Data | required | Provider user ID |
| `user` | Link -> User | required | Huf user |
| `state` | Select -> Pending, Linked, Revoked | required | State |
| `source` | Select -> Auto email, Admin, Self link | required | Source |
| `display_label` | Data |  | Display label |
| `linked_at` | Datetime |  | Linked at |
| `linked_by` | Link -> User |  | Linked by |
| `notes` | Small Text |  | Notes |

## Gateway Routing Rule (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_routing_rule/gateway_routing_rule.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `rule_type` | Select -> keyword, first_message, contact_attribute, fallback | required | Rule type |
| `match_value` | Data |  | Match value |
| `attribute` | Data |  | Attribute |
| `target_type` | Select -> solution, agent, human | required | Target type |
| `target` | Data |  | Target |
| `priority` | Int |  | Priority |
| `enabled` | Check |  | Enabled |

## Gateway Tool Policy

- **Module**: Huf
- **Schema**: `huf/huf/doctype/gateway_tool_policy/gateway_tool_policy.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `scope` | Data |  | Leave blank for a gateway-wide policy. A channel-scoped policy overrides the gateway-wide one for that conversation. |
| `mode` | Select -> Allow list, Deny list | required | Mode |
| `tools` | Small Text |  | Tool names, one per line (or comma separated). |
| `allow_cross_channel_send` | Check |  | Allow Slack send to another channel after a Slack read |

## Groq Settings (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/groq_settings/groq_settings.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `provider` | Link -> AI Provider |  | Provider |
| `api_url` | Data |  | API URL |
| `method` | Select -> POST, GET |  | Method |
| `auth_type` | Select -> Bearer Token, API Key Header, None |  | Auth Type |
| `file_param` | Data |  | File Param |
| `model` | Data |  | Model |
| `enabled` | Check |  | Enabled |
| `api_key` | Password |  | API Key |
| `response_path` | Data |  | Response Path |

## Huf API Key

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_api_key/huf_api_key.json`
- **Naming**: field:key_id

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `label` | Data | required | Label |
| `key_id` | Data |  | Key ID |
| `status` | Select -> Active, Revoked | required | Status |
| `expires_at` | Datetime |  | Expires At |
| `last_used_at` | Datetime |  | Last Used At |
| `hashed_secret` | Data |  | Hashed Secret |
| `scopes` | Small Text |  | Scopes (JSON list) |
| `agent_restriction_mode` | Select -> all, selected | required | Agent Restriction Mode |
| `restricted_agents` | Small Text |  | Restricted Agents (JSON list) |

## HUF App

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_app/huf_app.json`
- **Naming**: field:app_id

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `app_id` | Data | required | App ID |
| `title` | Data | required | Title |
| `description` | Small Text |  | Description |
| `route` | Data | required | Route |
| `icon` | Data |  | Icon |
| `icon_source` | Select -> Path, Uploaded, Generated, Default |  | Icon Source |
| `agent` | Link -> Agent |  | Agent |
| `alias` | Data |  | Alias |
| `www_template` | Data |  | Directory name under this app's own www/ (see huf.ai.app_seeding.scanner.find_www_template_dir). When set, HUF serves this app's declared route as a real portal page instead of inert launcher metadata (huf.ai.app_portal_renderer.HufAppPortalRenderer). |
| `theme_color` | Data |  | PWA theme color from the manifest. |
| `pwa_scope` | Data |  | PWA scope from the manifest (manifest field: scope). |
| `manifest_url` | Data |  | PWA web manifest URL from the manifest. |
| `static_routes` | Small Text |  | Allowlist of files (one per line, relative to the www template directory) served at <route>/<file> by HufAppPortalRenderer. |
| `category` | Data |  | Category |
| `sort_order` | Int |  | Sort Order |
| `version` | Data |  | Version |
| `launch_mode` | Select -> (blank), Route |  | Launch Mode |
| `required_huf_version` | Data |  | Required HUF Version |
| `permission_method` | Data |  | Permission Method |
| `is_public` | Check |  | Is Public |
| `delivery` | Select -> spa-deep-link, portal, desk |  | How this HUF App is delivered to users: spa-deep-link (default, launcher tile deep-links into the /huf SPA), portal (served as its own Jinja page under /huf/apps/<alias>, Phase 2), or desk (a classic frappe.ui.Page under /app, Phase 4). Coexists with the SPA tile; does not replace it. |
| `exposed_tables` | Small Text |  | Exposed Tables |
| `capabilities` | Small Text |  | Capabilities |
| `enabled` | Check |  | Enabled |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |
| `manifest_hash` | Data |  | Manifest Hash |
| `last_synced_at` | Datetime |  | Last Synced At |
| `sync_status` | Select -> (blank), Active, Invalid, Missing |  | Sync Status |
| `sync_error` | Small Text |  | Sync Error |

## Huf Config Resource

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_config_resource/huf_config_resource.json`
- **Naming**: format:{kind}-{resource_name}

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `kind` | Data | required | Kind |
| `bundle` | Data |  | The bundle that last applied this resource. |
| `resource_name` | Data | required | Resource Name |
| `doctype_name` | Data |  | DocType |
| `docname` | Data |  | Document |
| `content_hash` | Data |  | Content Hash |
| `secret_hash` | Data |  | Fingerprint of the secret reference last delivered to the resource. Never the secret. |
| `applied_by` | Link -> User |  | Applied By |
| `applied_at` | Datetime |  | Applied At |

## Huf Config Revision

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_config_revision/huf_config_revision.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `bundle` | Data | required | Bundle |
| `revision` | Int | required | Revision |
| `source_ref` | Data |  | Where the manifests came from, for example a Git commit or a spec version. |
| `applied_by` | Link -> User |  | Applied By |
| `applied_at` | Datetime |  | Applied At |
| `plan_id` | Data |  | Plan |
| `manifests_hash` | Data |  | Manifests Hash |
| `resource_count` | Int |  | Resources |
| `summary` | Code |  | Summary |
| `manifests` | Code |  | Manifests |

## Huf Data Table

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_data_table/huf_data_table.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `table_name` | Data | required | Table Name |
| `doctype_name` | Data | required | DocType Name |
| `autoname_method` | Select -> Autoincrement, Hash, By Field |  | Naming Method |
| `title_field_name` | Data |  | Title Field |
| `description` | Small Text |  | Description |
| `table_group` | Data |  | Table Group |
| `icon` | Data |  | Icon |
| `field_count` | Int |  | Field Count |
| `record_count` | Int |  | Record Count |
| `is_active` | Check |  | Is Active |

## HUF Document

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_document/huf_document.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data | required | Title |
| `parent_document` | Link -> HUF Document |  | Parent Document |
| `sort_order` | Int |  | Sort Order |
| `summary` | Small Text |  | Summary |
| `keywords` | Small Text |  | Comma separated |
| `body_markdown` | Long Text |  | Body (Markdown) |
| `body_html` | Long Text |  | Body (HTML cache) |
| `source_artifact` | Link -> Artifact |  | Source Artifact |
| `source_conversation` | Link -> Agent Conversation |  | Source Conversation |
| `created_by_agent` | Link -> Agent |  | Created By Agent |

## HUF Document Comment

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_document_comment/huf_document_comment.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `document` | Link -> HUF Document | required | Document |
| `body` | Text | required | Body |
| `resolved` | Check |  | Resolved |
| `resolved_by` | Link -> User |  | Resolved By |
| `resolved_on` | Datetime |  | Resolved On |

## Huf Event

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_event/huf_event.json`
- **Naming**: autoincrement

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `event_type` | Data | required | Event Type |
| `occurred_at` | Datetime | required | Occurred At |
| `subject_kind` | Data |  | Subject Kind |
| `subject_name` | Data |  | Subject |
| `gateway` | Data |  | Gateway the event belongs to, when it has one. Not a link, so deleting a gateway never waits on its events. |
| `flow` | Data |  | Flow |
| `bundle` | Data |  | Bundle |
| `actor` | Data |  | Actor |
| `run_id` | Data |  | Run |
| `operation_id` | Data |  | Operation |
| `dedupe_key` | Data |  | Hash of type, subject and transition. One event per transition: a repeat is dropped. |
| `data` | Code |  | Thin and redacted: ids and states, never message bodies. |

## HUF Project

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_project/huf_project.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `project_name` | Data | required | Project Name |
| `status` | Select -> Open, Archived | required | Status |
| `default_agent` | Link -> Agent |  | Convenience default only — does not imply ownership or access control. |
| `last_activity` | Datetime |  | Timestamp of the most recent activity (e.g. chat) within this project. |
| `description` | Small Text |  | Description |
| `instructions` | Long Text |  | System-prompt-like instructions applied to conversations within this project. |

## Huf Role

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_role/huf_role.json`
- **Naming**: field:role_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `role_name` | Data | required | Role Name |
| `description` | Small Text |  | Description |
| `is_system_role` | Check |  | System roles cannot be deleted or renamed. |
| `frappe_role` | Link -> Role |  | The underlying Frappe role that enforces DocType-level permissions. |
| `role_weight` | Int |  | Used to determine the highest role if a user is assigned multiple Frappe roles (higher weight takes precedence). |
| `permissions` | Table -> Huf Role Permission |  | Capabilities |

## Huf Role Permission (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_role_permission/huf_role_permission.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `capability` | Select -> agent.use, agent.create, agent.edit, agent.delete, agent.view_all, chat.use, chat.view_own, chat.view_all, knowledge.use, knowledge.create, knowledge.manage, tools.use, tools.create, tools.manage, flows.use, flows.create, flows.manage, flows.publish_sensitive, flows.execute_code, system.providers.manage, system.models.manage, system.mcp.manage, system.integrations.manage, system.settings.manage, data.tables.manage, data.records.create, data.records.view_own, data.records.view_all, data.records.edit_own, data.records.edit_all, users.invite, users.manage, roles.manage, execution_profile.manage, network_access_policy.manage, execution.approve, code_execution.run, ssh_connection.manage, ssh.run, ssh.approve, docker.run, developer.access, developer.keys.manage, channels.reply | required | Capability |
| `label` | Data |  | Label |

## Huf Secret Stash

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_secret_stash/huf_secret_stash.json`
- **Naming**: SS-.####

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `purpose` | Data | required | Purpose |
| `gateway` | Link -> Gateway |  | Gateway |
| `expires_at` | Datetime | required | Expires At |
| `consumed` | Check |  | Consumed |
| `consumed_at` | Datetime |  | Consumed At |
| `field_names` | Small Text |  | Comma-separated field ids (not secret). |
| `secret_fields` | Table -> Huf Secret Stash Field |  | Stashed Fields |

## Huf Secret Stash Field (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_secret_stash_field/huf_secret_stash_field.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `field_id` | Data | required | Field |
| `value` | Password |  | Value |

## Huf User Role

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_user_role/huf_user_role.json`
- **Naming**: field:user

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `user` | Link -> User | required | User |
| `full_name` | Data |  | Full Name |
| `huf_role` | Link -> Huf Role | required | Huf Role |
| `enabled` | Check |  | Enabled |
| `granted_by_default` | Check |  | Granted by Default |
| `invited_by` | Link -> User |  | Invited By |
| `invited_on` | Datetime |  | Invited On |

## Huf Voice Session

- **Module**: Huf
- **Schema**: `huf/huf/doctype/huf_voice_session/huf_voice_session.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `agent` | Data | required | Agent |
| `engine_key` | Data | required | Engine |
| `user` | Data |  | User |
| `conversation` | Data |  | Conversation |
| `nonce_hash` | Data |  | Nonce Hash |
| `claim_kind` | Select -> Nonce, Guest |  | Claim Kind |
| `expires_at` | Datetime | required | Expires At |
| `consumed_at` | Datetime |  | Consumed At |
| `provider_conversation_id` | Data |  | Provider Conversation ID |
| `agent_run` | Data |  | Agent Run |
| `outcome` | Select -> (blank), Attributed, Anonymous, Rejected |  | Outcome |

## Integration Credential (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/integration_credential/integration_credential.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `key` | Data | required | Key |
| `is_mandatory` | Check |  | Is Mandatory |
| `value` | Password |  | Value |
| `description` | Small Text |  | Description |

## Integration Recipient (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/integration_recipient/integration_recipient.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `recipient_name` | Data | required | A human-friendly label for this recipient (e.g. John Doe, Sales Alerts, Engineering Team) |
| `recipient_id` | Data | required | Service-specific ID: Telegram Chat ID, Slack User/Channel ID, Discord Channel ID, email address, etc. |
| `user` | Link -> User |  | Optionally link to a Frappe User account |

## Integration Service

- **Module**: Huf
- **Schema**: `huf/huf/doctype/integration_service/integration_service.json`
- **Naming**: field:service_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `service_name` | Data | required | Service Name |
| `category` | Select -> Communication, Project Management, Search, Data Sources, Finance, Google, Developer, Cloud, Media, Other | required | Category |
| `surface` | Select -> Integration, Gateway |  | Which UI surface owns this service: ordinary Integrations, or a messaging Gateway/channel. Deliberately not reqd: pre-existing user-created services predate this field and would fail validation on their next save. Empty is read as Integration. |
| `description` | Small Text |  | Description |
| `documentation_url` | Data |  | Documentation URL |
| `required_credentials` | JSON |  | JSON array of required credential keys. Example: [{"key": "api_key", "label": "API Key", "required": true}] |
| `is_builtin` | Check |  | Is Built-in |

## Integration Settings

- **Module**: Huf
- **Schema**: `huf/huf/doctype/integration_settings/integration_settings.json`
- **Naming**: format:{service}-{####}

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `service` | Link -> Integration Service | required | Integration Service |
| `display_label` | Data |  | A name you choose for this connection, such as Marketing Slack. Leave empty to use the service name and account. |
| `is_active` | Check |  | Is Active |
| `is_default` | Check |  | Use this as the default credential set for this service |
| `credentials` | Table -> Integration Credential | required | Add all required credentials for this integration |
| `recipients` | Table -> Integration Recipient |  | Define named recipients for this service. The agent can look up a recipient by name and get their service-specific ID (e.g. Telegram Chat ID, Slack User ID, Discord Channel ID). |
| `telegram_agent` | Link -> Agent |  | HUF Agent that will respond to messages received by this Telegram bot |
| `telegram_auto_setup_webhook` | Check |  | Automatically call setWebhook when this document is saved |
| `telegram_webhook_secret` | Password |  | Webhook Secret |
| `telegram_webhook_url` | Data |  | Webhook URL |
| `telegram_webhook_status` | Small Text |  | Webhook Status |
| `telegram_last_webhook_setup` | Datetime |  | Last Webhook Setup |
| `last_used` | Datetime |  | Last Used |
| `last_error` | Small Text |  | Last Error |
| `last_test_status` | Select -> (blank), Connected, Rejected, Not connected |  | Last Check Result |
| `last_test_at` | Datetime |  | Last Checked |
| `last_test_message` | Small Text |  | Last Check Message |
| `account_label` | Data |  | Connected As |

## Knowledge Ingestion

- **Module**: Huf
- **Schema**: `huf/huf/doctype/knowledge_ingestion/knowledge_ingestion.json`
- **Naming**: format:ING-{#####}

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `knowledge_source` | Link -> Knowledge Source | required | Knowledge Source |
| `status` | Select -> Queued, Scanning, Running, Completed, Completed with Errors, Failed, Cancelled |  | Status |
| `source_kind` | Select -> Upload, Zip, Directory, S3, SFTP |  | Source Kind |
| `source_config` | Small Text |  | Non-secret echo of the import config (e.g. bucket and prefix) |
| `total_items` | Int |  | Total Items |
| `submitted_by` | Link -> User |  | Submitted By |
| `started_at` | Datetime |  | Started At |
| `finished_at` | Datetime |  | Finished At |
| `error_message` | Small Text |  | Error Message |
| `slice_seq` | Int |  | Slice Seq |
| `manifest_json` | Long Text |  | Manifest JSON |

## Knowledge Input

- **Module**: Huf
- **Schema**: `huf/huf/doctype/knowledge_input/knowledge_input.json`
- **Naming**: Random

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `knowledge_source` | Link -> Knowledge Source | required | Knowledge Source |
| `ingestion` | Link -> Knowledge Ingestion |  | Ingestion |
| `input_type` | Select -> File, Text, URL | required | Input Type |
| `file` | Attach |  | Indexing time depends on file size and your embedding provider's speed. If indexing times out, increase litellm_embedding_timeout in site_config (default: 600s). |
| `file_name` | Data |  | File Name |
| `file_type` | Data |  | File Type |
| `text` | Long Text |  | Text |
| `title` | Data |  | Optional display name. Used as the source title in answers. |
| `url` | Data |  | URL |
| `external_key` | Data |  | External Key |
| `external_checksum` | Data |  | External Checksum |
| `attempts` | Int |  | Attempts |
| `skip_reason` | Select -> (blank), Duplicate, Unchanged, No Text, Too Large, Unsupported, Unsafe |  | Skip Reason |
| `source_hash` | Data |  | Source Hash |
| `chunks_created` | Int |  | Chunks Created |
| `character_count` | Int |  | Character Count |
| `processed_at` | Datetime |  | Processed At |
| `error_message` | Small Text |  | Error Message |
| `status` | Select -> Pending, Processing, Indexed, Error, Skipped |  | Status |

## Knowledge Source

- **Module**: Huf
- **Schema**: `huf/huf/doctype/knowledge_source/knowledge_source.json`
- **Naming**: field:source_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `source_name` | Data | required | Source Name |
| `description` | Small Text |  | Description |
| `knowledge_type` | Select -> sqlite_fts, sqlite_vec, sqlite_hybrid, chroma, pgvector, redis, zvec, weaviate, faiss, pinecone | required | Knowledge Type |
| `scope` | Select -> Site, Workspace, Agent, Global | required | Scope |
| `embedding_model` | Data |  | LiteLLM model identifier, e.g. openai/text-embedding-3-small |
| `vector_dimension` | Int |  | Must match the embedding model output dimensionality |
| `embedding_provider` | Link -> AI Provider |  | AI Provider for API key resolution |
| `chroma_mode` | Select -> File, Server |  | File: store on disk. Server: connect to a running Chroma server. |
| `chroma_host` | Data |  | Hostname or IP of the Chroma server (only used in Server mode) |
| `chroma_port` | Int |  | Port of the Chroma server (only used in Server mode) |
| `chroma_ssl` | Check |  | Enable if your Chroma server uses HTTPS |
| `pgvector_connection_mode` | Select -> External PostgreSQL, Site PostgreSQL |  | External PostgreSQL is recommended for MariaDB-backed Frappe sites. Site PostgreSQL is only valid when the Frappe site database is PostgreSQL. |
| `pgvector_table_name` | Data |  | PGVector table used for this knowledge source. Keep this stable after indexing. |
| `pgvector_distance_metric` | Select -> cosine, l2, inner_product |  | Vector distance metric used for retrieval. |
| `pgvector_host` | Data |  | Host |
| `pgvector_port` | Int |  | Port |
| `pgvector_database` | Data |  | Database |
| `pgvector_user` | Data |  | User |
| `pgvector_password` | Password |  | Password |
| `pgvector_sslmode` | Select -> prefer, require, disable, allow, verify-ca, verify-full |  | SSL Mode |
| `pgvector_index_type` | Select -> none, hnsw, ivfflat |  | Preferred vector index type. Backend implementation may create or validate this later. |
| `advanced_config` | Code |  | Backend-specific tuning parameters (e.g. HNSW settings). Controlled by the backend schema. |
| `storage_mode` | Select -> Frappe File | required | Storage Mode |
| `sqlite_file` | Attach |  | SQLite File |
| `sqlite_file_path` | Data |  | SQLite File Path |
| `chunk_size` | Int |  | Chunk Size |
| `chunk_overlap` | Int |  | Chunk Overlap |
| `status` | Select -> Pending, Indexing, Ready, Error, Rebuilding |  | Status |
| `last_indexed_at` | Datetime |  | Last Indexed At |
| `total_chunks` | Int |  | Total Chunks |
| `total_inputs` | Int |  | Total Inputs |
| `index_size_bytes` | Int |  | Index Size (bytes) |
| `error_message` | Small Text |  | Error Message |
| `disabled` | Check |  | Disabled |
| `test_connection` | Button |  | Test Connection |
| `source_app` | Data |  | Source App |
| `source_file` | Data |  | Source File |

## MCP Server

- **Module**: Huf
- **Schema**: `huf/huf/doctype/mcp_server/mcp_server.json`
- **Naming**: field:server_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `server_name` | Data | required | Unique identifier for this MCP server (e.g., 'gmail', 'github', 'frappe-erp') |
| `description` | Small Text |  | What capabilities this MCP server provides |
| `enabled` | Check |  | Enabled |
| `tool_namespace` | Data |  | Optional prefix for tool names (e.g., 'gmail' results in 'gmail.send_email') |
| `timeout_seconds` | Int |  | Request timeout for MCP server calls |
| `transport_type` | Select -> http, sse | required | Transport Type |
| `server_url` | Data | required | MCP server endpoint URL (e.g., 'https://mcp.example.com/mcp') |
| `auth_type` | Select -> none, api_key, bearer_token, custom_header, oauth |  | Auth Type |
| `auth_header_name` | Data |  | Header name for authentication (e.g., 'Authorization', 'X-API-Key') |
| `auth_header_value` | Password |  | The API key, bearer token, or header value (stored encrypted) |
| `oauth_status` | Select -> Not Connected, Connected, Token Expired |  | OAuth Status |
| `oauth_connect_button` | Button |  | Connect |
| `oauth_disconnect_button` | Button |  | Disconnect |
| `oauth_scope` | Small Text |  | Space-separated OAuth scopes (e.g. 'read write'). Leave blank for provider default. |
| `oauth_extra_authorize_params` | Small Text |  | Additional URL parameters for the authorization endpoint (e.g. {"user_scope": "...", "access_type": "offline"}) |
| `oauth_redirect_uri` | Data |  | Optional: Override the callback URL for strict providers or local testing. Leave blank to use HUF's default: {site_url}/mcp-oauth-callback. |
| `oauth_authorization_endpoint` | Data |  | e.g. https://higgsfield.ai/oauth/authorize |
| `oauth_token_endpoint` | Data |  | e.g. https://higgsfield.ai/oauth/token |
| `oauth_client_id` | Small Text |  | Client ID |
| `oauth_client_secret` | Password |  | Stored encrypted. Leave blank if using PKCE-only public client. |
| `oauth_access_token` | Password |  | Set automatically after OAuth flow. Stored encrypted. |
| `oauth_refresh_token` | Password |  | Set automatically after OAuth flow. Stored encrypted. |
| `oauth_token_expires_at` | Datetime |  | Token Expires At |
| `oauth_discovery_status` | Select -> Not Started, In Progress, Ready, Failed |  | Discovery Status |
| `oauth_resource_metadata_url` | Data |  | Resource Metadata URL |
| `oauth_authorization_server` | Data |  | Authorization Server |
| `oauth_registration_endpoint` | Data |  | Discovered DCR endpoint. |
| `oauth_client_registration_method` | Data |  | Client Registration Method |
| `oauth_metadata_json` | Code |  | Discovered Metadata JSON |
| `oauth_last_discovered_at` | Datetime |  | Last Discovered At |
| `oauth_discovery_error` | Small Text |  | Discovery Error |
| `custom_headers` | Table -> MCP Server Header |  | Additional HTTP headers to send with MCP requests |
| `sync_tools_button` | Button |  | Fetch available tools from the MCP server |
| `tools` | Table -> MCP Server Tool |  | Manage enabled tools from this server |
| `last_sync` | Datetime |  | Last Synced |
| `available_tools` | Code |  | Cached list of tools available from this MCP server |
| `enable_auto_sync` | Check |  | Automatically sync tools periodically |
| `auto_sync_interval` | Int |  | Interval in hours to auto-sync tools |

## MCP Server Header (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/mcp_server_header/mcp_server_header.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `header_name` | Data | required | Header Name |
| `header_value` | Password | required | Header Value |

## MCP Server Tool (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/mcp_server_tool/mcp_server_tool.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tool_name` | Data | required | Tool Name |
| `enabled` | Check |  | Enabled |
| `description` | Small Text |  | Description |
| `parameters` | Code |  | Parameters |
| `read_only_hint` | Check |  | Set from the server's tool annotations on sync. Tools not marked read-only are treated as having side effects. |
| `destructive_hint` | Check |  | Destructive |
| `requires_approval` | Check |  | When on, the agent cannot call this tool directly; use a flow with a human approval step, or turn this off to allow direct calls. |

## Meeting

- **Module**: Huf
- **Schema**: `huf/huf/doctype/meeting/meeting.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data |  | Title |
| `description` | Small Text |  | Description |
| `participants` | Small Text |  | Participants |
| `status` | Select -> Draft, Recording, Paused, Stopped, Transcribing, Summarizing, Completed, Failed |  | Status |
| `started_at` | Datetime |  | Started At |
| `stopped_at` | Datetime |  | Stopped At |
| `duration_seconds` | Int |  | Duration (Seconds) |
| `chunk_count` | Int |  | Chunk Count |
| `transcript` | Long Text |  | Transcript |
| `transcript_language` | Data |  | Transcript Language |
| `summary` | Long Text |  | Summary |
| `summary_agent_run` | Link -> Agent Run |  | Summary Agent Run |
| `context_prompted_at` | Datetime |  | Context Prompted At |
| `context_completed` | Check |  | Context Completed |
| `failed_step` | Select -> (blank), Model Not Configured, Transcription, Summary, No Audio Recorded |  | Failed Step |
| `last_error` | Small Text |  | Last Error |
| `error_log` | Long Text |  | Error Log |
| `is_system_owned` | Check |  | Is System Owned |

## Meeting Chat Message

- **Module**: Huf
- **Schema**: `huf/huf/doctype/meeting_chat_message/meeting_chat_message.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `meeting` | Link -> Meeting | required | Meeting |
| `role` | Select -> user, assistant | required | Role |
| `applied_to_summary` | Check |  | Applied To Summary |
| `content` | Long Text |  | Content |
| `error` | Small Text |  | Error |
| `is_system_owned` | Check |  | Is System Owned |

## Meeting Recording Chunk

- **Module**: Huf
- **Schema**: `huf/huf/doctype/meeting_recording_chunk/meeting_recording_chunk.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `meeting` | Link -> Meeting | required | Meeting |
| `sequence` | Int |  | Sequence |
| `audio_file` | Attach |  | Audio File |
| `upload_status` | Select -> Pending, Uploaded, Transcribing, Transcribed, Failed |  | Upload Status |
| `client_started_at` | Datetime |  | Client Started At |
| `duration_seconds` | Float |  | Duration (Seconds) |
| `transcript_text` | Long Text |  | Transcript Text |
| `transcription_error` | Small Text |  | Transcription Error |
| `retry_count` | Int |  | Retry Count |
| `is_system_owned` | Check |  | Is System Owned |

## Memory Policy

- **Module**: Huf
- **Schema**: `huf/huf/doctype/memory_policy/memory_policy.json`
- **Naming**: field:policy_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `policy_name` | Data | required | Policy Name |
| `description` | Small Text |  | What this policy is for and what it does — shown to whoever is choosing a policy for an agent. |
| `enabled` | Check |  | Enabled |
| `agent` | Link -> Agent |  | Agent |
| `scope_type` | Select -> Conversation, User, Role, Agent, Workspace, Site, Global | required | The bucket memory records are grouped under (a single conversation, a user, a role, an agent, a workspace, a site, or globally). Combined with the Allow *Scope Write toggles below to decide who can write into that bucket. |
| `scope_key` | Data |  | Optional fixed scope key. If empty, the runtime context (current user, agent, or site) decides the key at conversation time. |
| `capture_mode` | Select -> Manual, Agent Suggested, Automatic | required | Manual: only explicit user or tool-call writes create memory. Agent Suggested: a background job proposes records after each run and they always land as Draft for approval. Automatic: same background extraction, but records follow this policy's normal Approval Required / Default Status handling below. |
| `learning_agent` | Link -> Agent |  | Optional dedicated agent that runs background memory extraction (used when Capture Mode is Agent Suggested or Automatic) instead of the conversation's own agent. |
| `approval_required` | Check |  | When checked, every newly captured record is forced to Draft status regardless of Default Status below, and must be approved by a user before it becomes Active. Turn off to trust captured memory automatically. |
| `default_status` | Select -> Draft, Active | required | Status assigned to newly captured records when Approval Required is off. Ignored (records are always Draft) while Approval Required is checked. |
| `allowed_record_types` | Small Text |  | Optional newline-separated list of record types this policy may capture. Each line must exactly match one of Memory Record's Record Type options (currently: Fact, Preference, Research Note, Decision, Extracted Data, State, Summary, Policy Hint, Observation, Insight, Custom). A value that does not match one of those options is never usable: every save attempt using it is silently rejected (the agent's tool call returns a normal failure result, not an error, so nothing looks broken in the UI, and no record is ever created). Leave empty to allow all record types. |
| `inject_mode` | Select -> Never, Relevant Only, Always, Tool Only | required | Controls whether and how memory is pulled back into the agent's context at read time. Never: memory is never added to the prompt. Relevant Only: only records relevant to the current turn are auto-injected. Always: every active memory record for the scope is auto-injected on every turn. Tool Only: nothing is auto-injected; the agent must call a memory search tool to read it. |
| `max_records` | Int |  | Maximum number of memory records auto-injected into the prompt for a single turn (only applies when Inject Mode is Relevant Only or Always). 0 means inject nothing. |
| `token_budget` | Int |  | Maximum tokens of memory content allowed into the prompt per turn (only applies when Inject Mode is Relevant Only or Always). Records are added until this budget is used up, then the rest are dropped. |
| `allow_agent_write` | Check |  | Lets the agent itself write memory records via a tool call, not just users. If unchecked, every write attempt under this policy is blocked, regardless of the scope toggles below. |
| `allow_user_scope_write` | Check |  | Permits writing memory records scoped to the current user (Scope Type = User). |
| `allow_role_scope_write` | Check |  | Permits writing memory records scoped to a role (Scope Type = Role), shared across every user with that role. |
| `allow_agent_scope_write` | Check |  | Permits writing memory records scoped to the agent (Scope Type = Agent), shared across all of that agent's conversations. |
| `allow_site_scope_write` | Check |  | Permits writing memory records scoped globally to this site (Scope Type = Site), visible to every user and agent on it. Use sparingly. |
| `auto_promote_to_knowledge` | Check |  | When checked, memory records saved under this policy are automatically copied into a Knowledge Source once they meet or exceed both Min Confidence and Min Importance below, making them retrievable outside the memory system. |
| `knowledge_source` | Link -> Knowledge Source |  | Required when Auto Promote to Knowledge is enabled. The Knowledge Source that qualifying memory records are projected into. |
| `promotion_min_confidence` | Float |  | Minimum confidence score (0-1) a memory record must have to be auto-promoted. A record is promoted only when it meets or exceeds both this and Min Importance. |
| `promotion_min_importance` | Float |  | Minimum importance score (0-1) a memory record must have to be auto-promoted. A record is promoted only when it meets or exceeds both this and Min Confidence. |
| `ttl_days` | Int |  | Number of days before memory records saved under this policy expire and are archived. 0 means records never expire automatically. |
| `metadata_json` | JSON |  | Metadata JSON |

## Memory Record

- **Module**: Huf
- **Schema**: `huf/huf/doctype/memory_record/memory_record.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data | required | Title |
| `record_type` | Select -> Fact, Preference, Research Note, Decision, Extracted Data, State, Summary, Policy Hint, Observation, Insight, Custom | required | Record Type |
| `status` | Select -> Draft, Active, Archived, Expired, Superseded, Rejected | required | Status |
| `scope_type` | Select -> Conversation, User, Role, Agent, Workspace, Site, Global | required | Scope Type |
| `scope_key` | Data | required | Concrete scope identifier. |
| `visibility` | Select -> Private, Shared with Agent, Shared with Role, Site, Global | required | Visibility |
| `summary_text` | Text Editor | required | Summary Text |
| `data_json` | JSON |  | Canonical structured payload for this memory/data record. |
| `agent` | Link -> Agent |  | Agent |
| `conversation` | Link -> Agent Conversation |  | Conversation |
| `run` | Link -> Agent Run |  | Run |
| `source_type` | Select -> Conversation, Run, Manual, Event, Scheduled, Imported, Tool Output, Extracted | required | Source Type |
| `source_message` | Data |  | Source Message |
| `raw_context_excerpt` | Long Text |  | Raw Context Excerpt |
| `confidence` | Float |  | Confidence |
| `importance_score` | Float |  | Importance Score |
| `tags` | Small Text |  | Tags |
| `effective_from` | Datetime |  | Effective From |
| `effective_until` | Datetime |  | Effective Until |
| `ttl_days` | Int |  | TTL Days |
| `supersedes_memory_record` | Link -> Memory Record |  | Supersedes Memory Record |
| `metadata_json` | JSON |  | Metadata JSON |
| `promote_to_knowledge` | Check |  | Promote to Knowledge |
| `knowledge_source` | Link -> Knowledge Source |  | Knowledge Source |
| `knowledge_input` | Link -> Knowledge Input |  | Knowledge Input |
| `projection_status` | Select -> Not Indexed, Queued, Projected, Error, Removed |  | Projection Status |
| `last_projected_at` | Datetime |  | Last Projected At |
| `projection_error` | Small Text |  | Projection Error |

## Network Access Policy

- **Module**: Huf
- **Schema**: `huf/huf/doctype/network_access_policy/network_access_policy.json`
- **Naming**: field:policy_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `policy_name` | Data | required | A unique, human-readable name for this network access policy. |
| `rules` | Table -> Network Access Policy Rule |  | Allowlist of destination host/IP, port, and protocol combinations the sandbox broker may reach. |

## Network Access Policy Rule (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/network_access_policy_rule/network_access_policy_rule.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `host_or_cidr` | Data | required | Allowed destination hostname, IP address, or CIDR range (e.g. api.example.com or 10.0.0.0/8). |
| `port_range` | Data |  | Optional allowed port or port range (e.g. 443 or 1000-2000). Leave blank to allow any port. |
| `protocol` | Select -> https, http, tcp |  | Protocol |

## OpenAI Settings (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/openai_settings/openai_settings.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `provider` | Link -> AI Provider |  | Provider |
| `api_url` | Data |  | API URL |
| `method` | Select -> POST, GET |  | Method |
| `auth_type` | Select -> Bearer Token, API Key Header, None |  | Auth Type |
| `file_param` | Data |  | File Param |
| `model` | Data |  | Model |
| `enabled` | Check |  | Enabled |
| `api_key` | Password |  | API Key |
| `response_path` | Data |  | Response Path |

## Skill

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill/skill.json`
- **Naming**: field:skill_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `skill_name` | Data |  | Machine identifier. Derived from the title when left empty. |
| `title` | Data | required | Title |
| `skill_category` | Link -> Skill Category |  | Skill Category |
| `description` | Small Text |  | Description |
| `status` | Select -> Draft, Active, Error, Disabled | required | Status |
| `source_type` | Select -> Local, Git, Common Destination, App Provided | required | Source Type |
| `auto_load` | Check |  | If checked, this skill is loaded automatically when attached to an agent in Mandatory mode. |
| `skill_icon` | Data |  | Skill Icon |
| `source_url` | Data |  | Git URL or common destination URL this skill was imported from. |
| `source_path` | Data |  | Sub-path inside the source repository. |
| `source_ref` | Data |  | Branch, tag or commit reference. |
| `provider_app` | Data |  | App name when this skill is provided via the huf_skills hook. |
| `author` | Data |  | Author |
| `version` | Data |  | Version |
| `instructions` | Long Text |  | Guidelines injected into the agent system prompt when this skill is loaded. |
| `skill_tools` | Table -> Skill Tool |  | Tools |
| `skill_knowledge` | Table -> Skill Knowledge |  | Knowledge Sources |
| `skill_prompts` | Table -> Skill Prompt |  | Prompts |
| `skill_mcp_servers` | Table -> Skill MCP Server |  | MCP Servers |

## Skill Category

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill_category/skill_category.json`
- **Naming**: field:category_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `category_name` | Data | required | Category Name |
| `description` | Small Text |  | Description |
| `icon` | Data |  | Icon |
| `color` | Data |  | Hex color code for the category badge, e.g. #6366F1 |
| `parent_category` | Link -> Skill Category |  | Optional parent category for hierarchical grouping. |

## Skill Import Log

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill_import_log/skill_import_log.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `skill` | Link -> Skill |  | Skill |
| `status` | Select -> Success, Error | required | Status |
| `source_url` | Data |  | Source URL |
| `source_ref` | Data |  | Source Ref |
| `error_message` | Small Text |  | Error Message |

## Skill Knowledge (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill_knowledge/skill_knowledge.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `knowledge_source` | Link -> Knowledge Source | required | Knowledge Source |
| `mode` | Select -> Mandatory, Optional | required | Mode |
| `max_chunks` | Int |  | Max Chunks |
| `token_budget` | Int |  | Token Budget |
| `description` | Small Text |  | Description |

## Skill MCP Server (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill_mcp_server/skill_mcp_server.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `mcp_server` | Link -> MCP Server | required | MCP Server |
| `enabled` | Check |  | Enabled |

## Skill Prompt (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill_prompt/skill_prompt.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `prompt` | Link -> Agent Prompt | required | Prompt |
| `usage` | Select -> System, User | required | Usage |

## Skill Tool (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/skill_tool/skill_tool.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `tool` | Link -> Agent Tool Function | required | Tool |
| `required` | Check |  | Required |
| `description` | Small Text |  | Override the tool description for this skill. |

## Solution

- **Module**: Huf
- **Schema**: `huf/huf/doctype/solution/solution.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data | required | Title |
| `purpose` | Select -> answer, orders, support, bookings, updates, team, custom |  | Purpose |
| `status` | Select -> Live, Paused |  | Status |
| `test_mode` | Check |  | A test-mode solution is always kept Paused. |
| `description` | Small Text |  | Description |
| `solution_owner` | Link -> User |  | Owner |
| `primary_target_type` | Select -> (blank), Agent, Flow |  | Primary target |
| `primary_agent` | Link -> Agent |  | Agent |
| `primary_flow` | Link -> Flow Definition |  | Flow |

## SSH Connection

- **Module**: Huf
- **Schema**: `huf/huf/doctype/ssh_connection/ssh_connection.json`
- **Naming**: field:display_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `display_name` | Data | required | Display Name |
| `enabled` | Check |  | Enabled |
| `host` | Data | required | Host |
| `port` | Int | required | Port |
| `username` | Data | required | Username |
| `auth_method` | Select -> Password, Private Key | required | Auth Method |
| `password` | Password |  | Password |
| `private_key` | Password |  | Private Key |
| `private_key_passphrase` | Password |  | Private Key Passphrase |
| `host_key_verification` | Select -> Strict (Pinned) | required | Host Key Verification |
| `host_key_fingerprint` | Data |  | Host Key Fingerprint |
| `host_key_type` | Data |  | Host Key Type |
| `host_key_enrolled_by` | Link -> User |  | Host Key Enrolled By |
| `host_key_enrolled_on` | Datetime |  | Host Key Enrolled On |
| `last_tested_on` | Datetime |  | Last Tested On |
| `last_test_status` | Data |  | Last Test Status |
| `key_rotated_on` | Datetime |  | Key Rotated On |
| `last_error` | Small Text |  | Last Error |

## Teams Action Session

- **Module**: Huf
- **Schema**: `huf/huf/doctype/teams_action_session/teams_action_session.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `kind` | Data | required | Kind |
| `state` | Select -> Open, Decided, Expired | required | State |
| `expires_at` | Datetime | required | Expires at |
| `intended_user` | Link -> User |  | Intended user |
| `tenant_id` | Data |  | Tenant ID |
| `conversation_id` | Data |  | Conversation ID |
| `card_activity_id` | Data |  | Card activity ID |
| `payload` | JSON |  | Payload |
| `decided_by` | Link -> User |  | Decided by |
| `decision` | Data |  | Decision |

## Teams Conversation Reference

- **Module**: Huf
- **Schema**: `huf/huf/doctype/teams_conversation_reference/teams_conversation_reference.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `tenant_id` | Data | required | Tenant ID |
| `conversation_id` | Data | required | Conversation ID |
| `conversation_type` | Select -> personal, channel, groupChat | required | Conversation type |
| `installed` | Check |  | Installed |
| `last_seen_at` | Datetime |  | Last seen at |
| `service_url` | Data |  | Service URL |
| `team_id` | Data |  | Team ID |
| `channel_id` | Data |  | Channel ID |
| `user_aad_id` | Data |  | User AAD object ID |
| `bot_id` | Data |  | Bot ID |

## Teams Gateway Settings

- **Module**: Huf
- **Schema**: `huf/huf/doctype/teams_gateway_settings/teams_gateway_settings.json`
- **Naming**: field:gateway

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `allowed_tenants` | Small Text |  | One Microsoft Entra tenant ID (GUID) per line. Leave empty to allow only the bot's home tenant. |
| `bot_handle` | Data |  | Bot handle |
| `app_package_version` | Data |  | App package version |
| `private_output_policy` | Select -> Always private, Private when records touched, Channel |  | Private output policy |
| `help_text_override` | Small Text |  | Help text override |

## Teams Outbound Message

- **Module**: Huf
- **Schema**: `huf/huf/doctype/teams_outbound_message/teams_outbound_message.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `kind` | Select -> reply, card, card_update, proactive | required | Kind |
| `status` | Select -> Pending, Sent, Failed, Dead | required | Status |
| `idempotency_key` | Data | required | Idempotency key |
| `conversation_ref` | Data |  | Conversation reference |
| `conversation_id` | Data |  | Conversation ID |
| `service_url` | Data |  | Service URL |
| `tenant_id` | Data |  | Tenant ID |
| `payload` | JSON |  | Payload (redacted) |
| `attempts` | Int |  | Attempts |
| `next_attempt_at` | Datetime |  | Next attempt at |
| `provider_message_id` | Data |  | Provider message ID |
| `last_error` | Small Text |  | Last error |
| `sent_at` | Datetime |  | Sent at |

## Telegram Admin Audit

- **Module**: Huf
- **Schema**: `huf/huf/doctype/telegram_admin_audit/telegram_admin_audit.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `telegram_user_id` | Data |  | Telegram User ID |
| `frappe_user` | Link -> User |  | Frappe User |
| `gateway` | Link -> Gateway |  | Gateway |
| `action` | Data |  | Action |
| `reference_doctype` | Link -> DocType |  | Reference DocType |
| `reference_name` | Dynamic Link |  | Reference Name |
| `arguments_json` | Small Text |  | Arguments (redacted) |
| `result` | Data |  | Result |
| `detail` | Small Text |  | Detail |
| `confirmed_by_nonce` | Data |  | Confirmed By Nonce (hash) |
| `ip_address` | Data |  | IP Address |
| `ts` | Datetime |  | Timestamp |

## Telegram Admin Binding

- **Module**: Huf
- **Schema**: `huf/huf/doctype/telegram_admin_binding/telegram_admin_binding.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `telegram_user_id` | Data | required | Telegram User ID |
| `frappe_user` | Link -> User | required | Frappe User |
| `gateway` | Link -> Gateway | required | Gateway |
| `role_scope` | Select -> Viewer, Operator, Admin | required | Role Scope |
| `is_active` | Check |  | Active |
| `telegram_username` | Data |  | Telegram Username |
| `chat_id` | Data |  | Private Chat ID |
| `paired_at` | Datetime |  | Paired At |
| `last_seen_at` | Datetime |  | Last Seen At |

## Telegram Message Template

- **Module**: Huf
- **Schema**: `huf/huf/doctype/telegram_message_template/telegram_message_template.json`
- **Naming**: field:template_name

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `template_name` | Data | required | Short name agents and automations use to send this template. Lowercase letters, digits, dashes and underscores. |
| `gateway` | Link -> Gateway |  | Limit this template to one Telegram gateway. Leave empty to allow all Telegram gateways. |
| `is_active` | Check |  | Active |
| `language` | Data |  | Optional language code, for example en or pt-BR. |
| `parse_mode` | Select -> Plain, HTML, MarkdownV2 |  | Text formatting |
| `description` | Small Text |  | What this template is for. Shown to agents choosing a template. |
| `body` | Long Text |  | The message. Use {{name}} to insert a variable. |
| `variables` | Table -> Telegram Template Variable |  | Variables |
| `media_type` | Select -> none, photo, video, animation, document, audio, voice, sticker |  | Media type |
| `media` | Attach |  | File sent with the message. |
| `buttons_json` | Code |  | Optional buttons, in the same JSON format agents use for telegram-buttons. |
| `last_used_at` | Datetime |  | Last used |

## Telegram Template Variable (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/telegram_template_variable/telegram_template_variable.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `variable` | Data | required | Name used as {{name}} in the template body. Letters, digits and underscores. |
| `default_value` | Data |  | Used when the sender does not provide this variable. |
| `example` | Data |  | Sample value shown in previews. |

## Template Usage

- **Module**: Huf
- **Schema**: `huf/huf/doctype/template_usage/template_usage.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `whatsapp_account` | Data |  | WhatsApp account name. Plain text on purpose; never a Link to another app. |
| `template` | Data |  | Template |
| `language` | Data |  | Language |
| `solution` | Link -> Solution |  | Solution |
| `kind` | Select -> Owner, User |  | Kind |
| `source` | Select -> Declared, Observed |  | Source |

## Voice Engine

- **Module**: Huf
- **Schema**: `huf/huf/doctype/voice_engine/voice_engine.json`
- **Naming**: field:engine_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `engine_key` | Data | required | Stable identifier the engine registers itself under (e.g. elevenlabs_convai). |
| `label` | Data | required | Label |
| `kind` | Select -> (blank), composed, realtime |  | composed = HUF runs the loop over its own STT/TTS. realtime = the provider runs the conversation loop. |
| `provider` | Link -> AI Provider |  | Provider |
| `enabled` | Check |  | Enabled |

## WhatsApp Audience

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_audience/whatsapp_audience.json`
- **Naming**: WAUD-.#####

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `title` | Data | required | Title |
| `description` | Small Text |  | Description |
| `is_adhoc` | Check |  | Hidden from the audience library. |
| `externally_managed` | Check |  | Members are written only by the managing app through the audience API. |
| `managed_by` | Data |  | Managed by |
| `managed_by_user` | Data |  | The user who created the audience through the external API; only this user (or a System Manager) may change it. |
| `external_key` | Small Text |  | Recent refresh keys |
| `consent_source` | Data | required | For example: website sign-up form, checkout opt-in, in-store card. |
| `consent_basis` | Select -> opt-in form, checkout, in-store, inbound message, import with attestation | required | How consent was collected |
| `purpose_marketing` | Check |  | Marketing messages |
| `purpose_utility` | Check |  | Updates and utility messages |
| `purpose_events` | Check |  | Events and reminders |
| `default_consent_at` | Datetime |  | Default for members without their own date. Cannot be in the future. |
| `consent_attested_by` | Link -> User |  | Attested by |
| `consent_attested_at` | Datetime |  | Attested at |
| `member_count` | Int |  | Members |
| `suppressed_count` | Int |  | Suppressed (opted out) |

## WhatsApp Audience Member

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_audience_member/whatsapp_audience_member.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `audience` | Link -> WhatsApp Audience | required | Audience |
| `recipient` | Data | required | Digits-only E.164 phone. |
| `display_name` | Data |  | Name |
| `params` | JSON |  | {body:[...], header:[...], button:[...]} |
| `tags` | JSON |  | JSON list of strings. |
| `consent_source` | Data |  | Consent source (this contact) |
| `consent_at` | Datetime |  | Consent given at (this contact) |
| `source` | Data |  | Added by |
| `added_at` | Datetime |  | Added at |

## WhatsApp Broadcast

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_broadcast/whatsapp_broadcast.json`
- **Naming**: BCAST-.#####

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `title` | Data | required | Title |
| `status` | Select -> Draft, Scheduled, Queued, Running, Paused, Completed, Cancelled, Failed |  | Status |
| `pause_reason` | Data |  | Pause reason |
| `acknowledged_warnings` | Small Text |  | Acknowledged warnings |
| `resumed_by` | Data |  | Resumed by |
| `gateway` | Link -> Gateway | required | Gateway |
| `whatsapp_account` | Data |  | WhatsApp Account |
| `template` | Data | required | WhatsApp Templates document name. |
| `template_name` | Data |  | Template name |
| `language_code` | Data |  | Language |
| `category` | Data |  | MARKETING \| UTILITY \| AUTHENTICATION, snapshot at create/start. |
| `send_via` | Select -> messages, marketing_messages |  | marketing_messages = Meta Marketing Messages API (MARKETING templates only; needs MM API onboarding). |
| `audiences` | Table -> WhatsApp Broadcast Audience |  | Audiences |
| `body_params` | JSON |  | Default body params |
| `header_params` | JSON |  | Default header params |
| `button_params` | JSON |  | Default button params |
| `carousel_params` | Long Text |  | JSON: {cards:[...]}; merged under each recipient's params.carousel. Carousel templates only. |
| `consent_source` | Data |  | Where recipients opted in (form, checkout, ...). |
| `consent_attested` | Check |  | Opt-in attested |
| `consent_attested_by` | Link -> User |  | Attested by |
| `consent_attested_at` | Datetime |  | Attested at |
| `max_recipients` | Int |  | Max recipients |
| `mps` | Int |  | Pacing target, capped by the number's throughput. |
| `cost_estimate` | JSON |  | Cost estimate |
| `scheduled_at` | Datetime |  | Scheduled at |
| `scheduled_by` | Link -> User |  | Scheduled by |
| `started_by` | Link -> User |  | Started by |
| `started_at` | Datetime |  | Started at |
| `finished_at` | Datetime |  | Finished at |
| `total` | Int |  | Total |
| `queued` | Int |  | Queued |
| `sending` | Int |  | Sending |
| `sent` | Int |  | Sent |
| `delivered` | Int |  | Delivered |
| `read` | Int |  | Read |
| `failed` | Int |  | Failed |
| `deferred` | Int |  | Deferred |
| `unknown` | Int |  | Unknown |
| `skipped` | Int |  | Skipped |
| `fallback_channels` | Small Text |  | Ordered JSON list, e.g. ["sms","email"]. Needs fallback_body. |
| `fallback_body` | Text |  | Plain text sent on fallback legs (required; never derived from the template). |
| `fallback_body_kind` | Select -> (blank), marketing, transactional |  | marketing needs an explicit marketing opt-in on each channel; transactional does not. Never otp/utility. |
| `fallback_sms_gateway` | Link -> Gateway |  | Fallback SMS gateway |
| `fallback_email_gateway` | Link -> Gateway |  | Fallback email gateway |

## WhatsApp Broadcast Audience (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_broadcast_audience/whatsapp_broadcast_audience.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `audience` | Link -> WhatsApp Audience | required | Audience |
| `tag_filter_mode` | Select -> any, all |  | Tag match |
| `tags` | JSON |  | Tags |
| `exclude` | Check |  | Exclude these contacts |

## WhatsApp Broadcast Recipient

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_broadcast_recipient/whatsapp_broadcast_recipient.json`
- **Naming**: By script

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `broadcast` | Link -> WhatsApp Broadcast | required | Broadcast |
| `recipient` | Data | required | Digits-only E.164 phone, or BSUID. |
| `status` | Select -> queued, sending, sent, delivered, read, failed, deferred, unknown, skipped |  | Status |
| `skip_reason` | Data |  | Skip reason |
| `params` | JSON |  | Overrides Broadcast default params: {body:[...]\|{...}, header:..., buttons:[...]} |
| `wamid` | Data |  | Message ID (wamid) |
| `message_status` | Data |  | accepted \| held_for_quality_assessment |
| `opaque_ref` | Data |  | Echoed by Meta in biz_opaque_callback_data; equals the document name. |
| `attempts` | Int |  | Attempts |
| `next_attempt_at` | Datetime |  | Next attempt at |
| `error_code` | Int |  | Error code |
| `error_message` | Small Text |  | Error message |
| `consent_source` | Data |  | Opt-in source |
| `consent_at` | Datetime |  | Opted in at |
| `audience` | Data |  | Audience |
| `sent_at` | Datetime |  | Sent at |
| `delivered_at` | Datetime |  | Delivered at |
| `read_at` | Datetime |  | Read at |
| `failed_at` | Datetime |  | Failed at |
| `fallback_channels` | Small Text |  | Ordered JSON list, e.g. ["sms","email"]. Needs fallback_body. |
| `fallback_body` | Text |  | Plain text sent on fallback legs (required; never derived from the template). |
| `fallback_body_kind` | Select -> (blank), marketing, transactional |  | marketing needs an explicit marketing opt-in on each channel; transactional does not. Never otp/utility. |
| `fallback_sms_gateway` | Link -> Gateway |  | Fallback SMS gateway |
| `fallback_email_gateway` | Link -> Gateway |  | Fallback email gateway |
| `fallback_email` | Data |  | Fallback email |
| `channel_delivered` | Data |  | Channel delivered |
| `fallback_attempts` | Code |  | Fallback attempts |

## WhatsApp Broadcast Settings (single)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_broadcast_settings/whatsapp_broadcast_settings.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `max_recipients_default` | Data |  | Used when a broadcast does not set its own cap. 0 = no limit. Leave blank to use the default (1000). |
| `max_recipients_ceiling` | Data |  | No broadcast may ask for more than this. 0 = no limit. Leave blank to use the default (10000). |
| `max_rows_per_broadcast` | Data |  | Includes skipped contacts. Leave blank to use the default (50000). |
| `max_rows_per_request` | Data |  | How many recipients one add call accepts. Leave blank to use the default (10000). |
| `max_csv_mb` | Data |  | Largest CSV text accepted in one request. Leave blank to use the default (2). |
| `min_phone_digits` | Data |  | Numbers with fewer digits are rejected as invalid. Leave blank to use the default (8). |
| `default_mps` | Data |  | Used when a broadcast sets no speed. Leave blank to use the default (20). |
| `max_mps_cap` | Data |  | Meta's default throughput is 80/s. When Meta reports a rate it is used unless you set a lower cap here. Leave blank to use the default (80). |
| `ramp_first_batch` | Data |  | Sending starts small, then doubles each chunk. Leave blank to use the default (20). |
| `max_batch` | Data |  | Upper bound for one chunk. Leave blank to use the default (200). |
| `max_attempts` | Data |  | After this many tries a recipient is marked failed. Leave blank to use the default (5). |
| `auth_defer_seconds` | Data |  | The recipient is retried after this delay. Leave blank to use the default (300). |
| `gateway_down_defer_seconds` | Data |  | The recipient is retried after this delay. Leave blank to use the default (300). |
| `held_throttle_enabled` | Select -> (blank), On, Off |  | Cuts speed to a quarter while many messages are held for quality assessment. Leave blank to use the default (True). |
| `held_ratio_limit` | Data |  | Share of recent sends held by Meta before sending slows. Leave blank to use the default (0.3). |
| `held_window` | Data |  | How many recent sends are examined. Leave blank to use the default (50). |
| `min_held_sample` | Data |  | Avoids slowing on one held message out of two. Leave blank to use the default (10). |
| `one_active_per_gateway` | Select -> (blank), On, Off |  | On: only one broadcast sends from a gateway at a time. Off: broadcasts run side by side and share the gateway's sending speed and its 24-hour contact budget. Leave blank to use the default (True). |
| `concurrent_broadcast_max` | Int |  | Only used when one running broadcast per gateway is off. Blank or 0 = no limit. Otherwise 2 to 50. |
| `require_typed_count` | Select -> (blank), On, Off |  | The start step asks for the queued count (callers using API keys skip the typing). Leave blank to use the default (True). |
| `require_consent_attestation` | Select -> (blank), On, Off |  | Meta requires opt-in for business-initiated messages; this box is Huf's record of it. Leave blank to use the default (True). |
| `rate_create_broadcast` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_add_recipients` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_remove_recipient` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (120). |
| `rate_delete_broadcast` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (30). |
| `rate_attest_consent` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_start_broadcast` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (30). |
| `rate_pause_broadcast` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_resume_broadcast` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_cancel_broadcast` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_pause_all` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (30). |
| `rate_limits_read` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (120). |
| `rate_limits_write` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (30). |
| `rate_audience_read` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (240). |
| `rate_audience_write` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (60). |
| `rate_audience_import` | Data |  | Requests allowed per minute for this action, per caller address. Leave blank to use the default (20). |
| `audience_max_members` | Data |  | An audience stops accepting new contacts at this size. Leave blank to use the default (200000). |
| `audience_inline_import_rows` | Data |  | Larger imports run in the background. Leave blank to use the default (10000). |
| `audience_max_import_rows` | Data |  | Most contacts one import may hold. Leave blank to use the default (200000). |
| `audience_max_csv_mb` | Data |  | Largest CSV text accepted for an audience import. Leave blank to use the default (20). |
| `audience_max_tags_per_member` | Data |  | Most tags one contact can carry. Leave blank to use the default (20). |
| `audience_max_tag_length` | Data |  | Longest tag accepted. Leave blank to use the default (50). |
| `audience_max_name_length` | Data |  | Longer names are rejected on import. The stored name field holds 140 characters. Leave blank to use the default (140). |
| `audience_max_remove_per_request` | Data |  | Most contacts one remove call accepts. Leave blank to use the default (10000). |
| `audience_page_size_max` | Data |  | Largest page of members or audiences returned at once. Leave blank to use the default (200). |
| `audience_max_selection_items` | Data |  | Most audiences one broadcast selection may combine. Leave blank to use the default (25). |

## WhatsApp Flow Cache

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_flow_cache/whatsapp_flow_cache.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `flow_id` | Data | required | Flow ID |
| `flow_name` | Data |  | Name |
| `status` | Data |  | Status |
| `categories` | Small Text |  | Categories |
| `last_synced` | Datetime |  | Last synced |

## WhatsApp Flow Response

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_flow_response/whatsapp_flow_response.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `conversation` | Link -> Channel Conversation |  | Conversation |
| `gateway_event` | Data |  | Gateway Event |
| `flow` | Link -> WhatsApp Flow Cache |  | Flow |
| `flow_token` | Data |  | Flow token |
| `received_at` | Datetime |  | Received at |
| `response` | JSON |  | Response |

## WhatsApp Order

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_order/whatsapp_order.json`
- **Naming**: format:WAO-{#####}

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `gateway` | Link -> Gateway | required | Gateway |
| `conversation` | Link -> Channel Conversation |  | Conversation |
| `contact_handle` | Data |  | Contact handle |
| `status` | Select -> Draft, Confirmed, Paid, Cancelled, Shipped | required | Status |
| `payment_status` | Data |  | Payment status |
| `items` | Table -> WhatsApp Order Item |  | Items |
| `total` | Float |  | Total |
| `currency` | Data |  | Currency |
| `customer_note` | Small Text |  | Customer note |
| `payment_link` | Data |  | Payment link |
| `source_message_id` | Data |  | Source message ID |
| `reminder_sent_at` | Datetime |  | Cart reminder sent at |
| `reminder_attempted_at` | Datetime |  | Cart reminder last failed at |

## WhatsApp Order Item (child table)

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_order_item/whatsapp_order_item.json`
- **Naming**: -

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `retailer_id` | Data | required | Retailer ID |
| `item_name` | Data |  | Item name |
| `qty` | Float |  | Qty |
| `price` | Float |  | Price |
| `currency` | Data |  | Currency |

## WhatsApp Send Key

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_send_key/whatsapp_send_key.json`
- **Naming**: field:key_hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `key_hash` | Data | required | sha256 of gateway + idempotency material; the unique claim. |
| `gateway` | Data |  | Gateway |
| `agent_run` | Data |  | Agent run |
| `recipient` | Data |  | Recipient |
| `action` | Data |  | Action |
| `status` | Select -> Pending, Sent |  | Status |
| `message_id` | Data |  | WhatsApp message id |
| `claimed_at` | Datetime |  | Claimed at |
| `expires_at` | Datetime |  | Expires at |
| `result` | Long Text |  | Original tool result |
| `solution` | Link -> Solution |  | Solution |
| `request_hash` | Data |  | sha256 of the request body of a REST send; the same key with a different body is refused. |

## WhatsApp Status Pending

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_status_pending/whatsapp_status_pending.json`
- **Naming**: hash

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `wamid` | Data | required | WAMID |
| `status` | Data | required | Status |
| `timestamp` | Data |  | Meta timestamp |
| `gateway` | Link -> Gateway |  | Gateway |
| `opaque_ref` | Data |  | Opaque ref |
| `errors` | Small Text |  | Errors (JSON) |
| `received_at` | Datetime |  | Received at |
| `attempts` | Int |  | Sweep attempts |

## WhatsApp Template Draft

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_template_draft/whatsapp_template_draft.json`
- **Naming**: format:WATD-{#####}

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `template_name` | Data | required | Template name |
| `language_code` | Data | required | Language code |
| `category` | Data |  | Category |
| `whatsapp_account` | Data |  | WhatsApp Account |
| `status` | Select -> Draft, Pending Review, Submitting, Approved & Submitted, Rejected, Failed |  | Status |
| `payload` | JSON |  | Create payload |
| `requested_by` | Data |  | Requested by |
| `requested_via` | Select -> User, Agent run |  | Requested via |
| `agent_run` | Data |  | Agent run |
| `reviewed_by` | Data |  | Reviewed by |
| `reviewed_at` | Datetime |  | Reviewed at |
| `review_note` | Small Text |  | Review note |
| `submitted_template` | Data |  | Submitted template |
| `submit_error` | Small Text |  | Submit error |

## WhatsApp Template Extra

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_template_extra/whatsapp_template_extra.json`
- **Naming**: field:state_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `state_key` | Data | required | <WhatsApp Account>::<template document name>: extras belong to exactly one account. |
| `whatsapp_account` | Data |  | WhatsApp Account |
| `template` | Data | required | Template |
| `template_id` | Data |  | Meta template ID |
| `created_via` | Select -> (blank), Huf, Meta sync |  | Created via |
| `last_synced_at` | Datetime |  | Last synced at |
| `parameter_format` | Select -> (blank), POSITIONAL, NAMED |  | Parameter format |
| `header_format` | Data |  | Full Meta header format (TEXT, IMAGE, VIDEO, DOCUMENT, LOCATION). |
| `ttl_seconds` | Int |  | Message TTL (seconds) |
| `named_samples` | JSON |  | Named samples |
| `components_json` | JSON |  | The exact Meta components Huf sent / last synced. |

## WhatsApp Template State

- **Module**: Huf
- **Schema**: `huf/huf/doctype/whatsapp_template_state/whatsapp_template_state.json`
- **Naming**: field:state_key

| Fieldname | Type | Required | Description |
|---|---|---|---|
| `state_key` | Data | required | <WhatsApp Account>::<template document name>: a template state belongs to exactly one account. |
| `template` | Data | required | Template |
| `template_id` | Data |  | Meta template ID |
| `whatsapp_account` | Data |  | WhatsApp Account |
| `status` | Data |  | Status |
| `category` | Data |  | Category |
| `previous_category` | Data |  | Previous category |
| `correct_category` | Data |  | Meta suggested category |
| `rejected_reason` | Data |  | Rejected reason |
| `rejection_recommendation` | Small Text |  | Rejection recommendation |
| `other_info` | Small Text |  | Other info |
| `quality_score` | Data |  | Quality (GREEN/YELLOW/RED/UNKNOWN) |
| `quality_raw` | JSON |  | Quality (raw from Meta) |
| `last_event` | Data |  | Last event |
| `last_event_at` | Datetime |  | Last event at |
| `last_meta_update` | Datetime |  | Last Meta update |
| `edit_log` | JSON |  | ISO timestamps of edits made while the template was APPROVED (Meta quota: 1 per 24h, 10 per 30 days). |
| `components` | JSON |  | Last components array seen from Meta. |
