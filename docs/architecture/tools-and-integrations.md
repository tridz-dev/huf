# Tools and Integrations

HUF gives agents two very different kinds of tools: a handful of **core/standard tools** (OCR, image generation, TTS, STT) hard-coded into `huf/ai/handlers/media.py` and dispatched through `huf/ai/sdk_tools.py`, and an **integration catalog** (Slack, GitHub, Google, ERPNext, and others) registered through the `huf_tools` app hook used by third-party apps. This doc covers the former, plus how both kinds get discovered, synced, and cached, and how file attachments/audio get routed into OCR/STT automatically.

## How a tool becomes callable

Every native tool an agent can call — core, integration, or CRUD — is ultimately an **`Agent Tool Function`** document. `create_agent_tools()` (`huf/ai/sdk_tools.py`) builds the SDK-facing `FunctionTool` list. It creates linked MCP tools separately through `huf.ai.mcp_client.create_mcp_tools` and combines them with native tools.

1. Load native tools via `PermissionAwareToolRegistry.get_allowed_tools(agent, user)` (`huf/ai/tools/registry.py`), which resolves each `Agent Tool Function` linked on the agent and applies the permission gates described below.
2. Resolve each allowed tool doc's `function_doc.types` through the shared `TYPE_TO_FUNCTION_PATH` map in `huf/ai/tools/support/function_paths.py`. `"Custom Function"` and `"App Provided"` types use the `function_path` stored on the document directly; client-side tools resolve through their own constant. `huf/ai/sdk_tools.py` and deterministic invocation share this resolver.

So "core tools" and "integration tools" are not structurally different at runtime — they're both `Agent Tool Function` rows. The difference is *how the row gets created*: core tools are inserted directly by `huf/install.py` during `after_install`/`after_migrate`; integration tools are discovered from the `huf_tools` hook (see below).

### Permission gating

`PermissionAwareToolRegistry.get_allowed_tools()` (`huf/ai/tools/registry.py`) applies per-tool role and permission checks before native tools reach `create_agent_tools()`. A `required_roles` value must match one of the user's roles; `Administrator` bypasses this check, and outbound tools without explicit roles default to `System Manager`; the `whatsapp` tool (it only replies inside the current conversation) is also open to anyone holding the `channels.reply` capability (`huf/ai/tools/support/capability_roles.py`), so a service role such as `Channel Builder Service` can run chat Flows without System Manager. Read-only tools block the listed mutating types. Guest access is denied unless `allowed_for_guest` is set; that explicit allowance returns before the `reference_doctype` permission check. Other users with a `reference_doctype` are checked with `frappe.has_permission()` using the configured or type-implied permission. Additional gates cover specific capabilities: Code Execution tools require `code_execution.run`, `agent.allow_code_execution`, and an enabled Execution Profile; the SSH tool requires `ssh.run`, `agent.allow_ssh`, and an enabled SSH Connection; Docker execution requires `docker.run`. `ask_user` and document-artifact tools also check the corresponding agent/model capability. The code-execution gate matches the tool type; SSH and Docker gates match the function path or tool name.

`huf/ai/sdk_tools.py` itself is now mostly re-exports — `from huf.ai.handlers.media import *` etc. (`huf/ai/sdk_tools.py`) — kept so existing `function_path` strings like `huf.ai.sdk_tools.handle_ocr_document` keep resolving. The actual handler implementations live in `huf/ai/handlers/media.py`, `huf/ai/handlers/crud.py`, `huf/ai/conversation_data_tools.py`, and `huf/ai/handlers/agent_runner.py`.

## Core/standard tools

These are the tools `huf/install.py` creates (or updates) as `Agent Tool Function` records automatically on `after_install`/`after_migrate` (`huf/install.py` and `:153-183`), so every HUF install has them available without any app registering a hook. Handler code lives in `huf/ai/handlers/media.py`.

| Tool name | Handler | Installer | Tool Type |
|---|---|---|---|
| `ocr_document` | `huf.ai.handlers.media.handle_ocr_document` (`huf/ai/handlers/media.py`) | `create_ocr_document_tool` (`huf/install_ocr_tool.py`) | `OCR` |
| `generate_image` | `huf.ai.handlers.media.handle_generate_image` (`huf/ai/handlers/media.py`) | `create_image_generation_tool` (`huf/install.py`) | `Generation` |
| `generate_audio` | `huf.ai.handlers.media.handle_generate_audio` (`huf/ai/handlers/media.py`) | `create_generate_audio_tool` (`huf/install.py`) | `Audio Generation` |
| `transcribe_audio` | `huf.ai.handlers.media.handle_transcribe_audio` (`huf/ai/handlers/media.py`) | `create_transcribe_audio_tool` (`huf/install.py`) | `Transcription` |

All four are registered under `function_path`s that point at `huf.ai.sdk_tools.<name>` (the re-export shim), even though the real code is in `huf/ai/handlers/media.py`.

The **scoped-memory tools** (`save_memory_record`, `search_memory_records`, `get_memory_record`, `archive_memory_record`, `promote_memory_to_knowledge`, created by `create_memory_tools()`, `huf/install.py`) and the **conversation-data tools** (`get_conversation_data`, `set_conversation_data`, `load_conversation_data`) are also core/system tools by this definition, but they're documented in [`memory.md`](./memory.md) rather than here — see that doc for their resolution, injection, and API-permission behavior.

There is no dedicated `web_search` tool. The closest built-in capability is `handle_perplexity_search` (`huf/ai/tools/perplexity.py`), dispatched when an `Agent Tool Function.types == "Perplexity Search"`, reading the API key from `perplexity_api_key` in `site_config.json` (falling back to the `PERPLEXITY_API_KEY` env var). Unlike the four tools above, no installer auto-creates a `Perplexity Search` tool record — one has to be created manually (or by an app's `huf_tools` hook) before it's usable. The generated integration inventory covers `ALL_INTEGRATION_TOOLS` only; it does not describe `web_search` as a default tool.

### `ocr_document`

`handle_ocr_document` (`huf/ai/handlers/media.py`) requires `agent_name` (auto-injected from run context). An OCR `model` override that resolves to an `AI Model` uses that model's linked provider and API key; otherwise the agent's provider is used. The file type and selected provider determine the extraction strategy in `extract_document()` (`huf/ai/ocr_engine.py`). Accepted params: `file_id`, `file_url` (fallback, resolves both `/files/` and `/private/files/` paths and picks the newest File record on a name collision), `pages` (PDF only), `include_images` (PDF + OCR-endpoint only), and `model` (override).

`extract_document` resolves the `File` doc (`_resolve_file_doc`, `huf/ai/ocr_engine.py`), enforces a read-permission check and a path-traversal guard against the site's files directory, hashes the file (SHA-256, for the `file_hash` field callers can use to verify the processed content), and then picks an extraction **strategy** via `_determine_strategy()` (`huf/ai/ocr_engine.py`):

- **Images** → always `vision`.
- **PDFs** → `vision` for `google`, `gemini`, `vertex_ai`, `anthropic`, `openai`; `ocr` (LiteLLM OCR endpoint) for `mistral`, `azure`; `local_pdf` (pypdf/PyPDF2) for everything else.
- **Office/text documents** (DOCX, XLSX, PPTX, TXT, MD, HTML, CSV, JSON, XML, LOG) → `local` extractors (no API cost).
- **Unknown types** → `local` if they look text-ish, otherwise `vision` if small enough.

If the primary strategy fails, PDFs fall back to `local_pdf`; other failures fall back to `vision` if a vision default model exists for the provider and the file is under the 25 MB base64 limit (`_MAX_BASE64_FILE_SIZE`, `huf/ai/ocr_engine.py`).

**This is a real discrepancy from the old monolith.** The previous `AGENTS.md` claimed PDFs go to the LiteLLM OCR endpoint for "Mistral, Azure, Google/Gemini/Vertex" and to local pypdf extraction only for "OpenAI, Anthropic". The current code instead routes `google`/`gemini`/`vertex_ai`/`anthropic`/`openai` PDFs through **vision models**, and reserves the OCR endpoint strictly for `mistral`/`azure`. This changed at some point after the old doc was written and was never updated there.

Result strategies returned to callers: `local`, `local_pdf`, `ocr`, `vision` — this part of the old doc was correct.

### `generate_image`

`handle_generate_image` (`huf/ai/handlers/media.py`) uses the agent's `image_generation_model` AI Model link when configured, including that model's provider for credentials and model-name normalization. Otherwise `_get_default_image_model()` selects the provider default. The handler has no per-call `model` parameter; configure the Agent field to override the default.

### `generate_audio` (TTS) and `transcribe_audio` (STT)

See [Audio, STT, and TTS model routing](#audio-stt-and-tts-model-routing) below.

## Tool discovery and hook-based registration

Apps (including HUF's own integration catalog) register tools by exposing a `huf_tools` hook in their `hooks.py`:

```python
huf_tools = [
    "my_app.tools.custom_tool",       # dotted path to a dict, or a list of dicts
    ["my_app.tools.tool1", "my_app.tools.tool2"],
]
```

Each resolved entry is expected to be a dict with at least `tool_name` and `function_path`; `description`, `category`/`tool_type`, `parameters` (list of `{name/fieldname, type, required, description, label}`), and `service` are optional. `_normalize_hook_tools()` (`huf/ai/tools/registry.py`) flattens strings (imported via `frappe.get_attr`), dicts, and nested lists into a flat list of tool-definition dicts.

HUF registers its integration catalog from `huf.ai.tools._registry.ALL_INTEGRATION_TOOLS` along with separate gateway-reply, gateway-send, handoff, and WhatsApp broadcast groups (`huf/hooks.py`). The generated [`../reference/tools.generated.md`](../reference/tools.generated.md) covers the registry catalog only; it is not a complete inventory of every group exposed through the hook.

### Sync process (`huf/ai/tools/registry.py`)

`sync_discovered_tools()` (`huf/ai/tools/registry.py`, whitelisted) does the actual work:

1. `get_tools_by_app()` (`:301`) reads `frappe.get_hooks("huf_tools", app_name=app)` for each app to scan and normalizes the entries.
2. Missing `Agent Tool Type` records are created first. `commit_if_background()` commits this work explicitly only outside an HTTP request, where Frappe does not manage the transaction. Each discovered function path is then checked for required fields and importability/callability (`importlib.import_module` + `getattr`, with a per-`function_path` validation cache to avoid repeating checks during the sync). Invalid functions are skipped and collected into an `errors` list.
3. Valid tools are upserted as `Agent Tool Function` documents with `types = "App Provided"`, `tool_type` set from `category`/`tool_type`, and `provider_app` set to the owning app name (batched: one query to fetch existing docs by name, then per-doc create/update).
4. When doing an **unfiltered scan** (`apps_to_scan=None`), any existing `"App Provided"` tool whose name is no longer produced by the scanned hooks is deleted as orphaned. Pass `use_cache=False` to guarantee that every installed app is scanned. Incremental syncs with an explicit app filter, including `sync_app_tools(app_name)`, do not perform orphan cleanup.

`sync_app_tools(app_name)` (`huf/ai/tools/registry.py`) is a thin wrapper that calls `sync_discovered_tools(apps_to_scan=[app_name])` for a single app; because it uses an app filter, it does not run orphan cleanup. It is wired to `after_uninstall` (`huf/hooks.py`). `to_sync_tools = "huf.ai.tools.registry.sync_discovered_tools"` (`huf/hooks.py`) lets apps invoke the sync through a hook name.

Full syncs happen at `after_install` (`huf/install.py`, `use_cache=False`) and `after_migrate` (`huf/install.py`, `use_cache=False`) — both force a complete rescan regardless of cache.

### Caching

Caching here is about **skipping unchanged apps during a scan**, not about caching tool definitions in Redis. The helpers live in `huf/ai/tools/support/scan_cache.py` and are used by `huf/ai/tools/registry.py`:

- `_get_app_modified_time(app_name)` uses the mtime of that app's `hooks.py` file as a cheap proxy for "did this app's tool registrations change".
- `_get_cached_scans()` / `_update_cached_scans()` persist a `{app_name: last_scan_iso_timestamp}` map as a JSON string in the `last_app_scans` field on the `Agent Settings` singleton doctype.
- `_get_apps_to_scan()` diffs `frappe.get_installed_apps()` against that cache: an app is rescanned if it has no cache entry, or if its `hooks.py` mtime is newer than its last recorded scan time.

**This differs from the old monolith's description.** The previous `AGENTS.md` invented cache key names — `huf:discovered_tools` and `huf:app_modification_times` — that do not exist anywhere in the current code; there is no Redis-backed "Tool Discovery Cache" separate from tool definitions. The only persisted state is the single JSON blob on `Agent Settings.last_app_scans`, keyed by app name to a timestamp, used purely to decide *whether to rescan*, not to cache the discovered tool definitions themselves (those live as `Agent Tool Function` documents, which is itself the durable store).

`use_cache=True` is only honored when `apps_to_scan is None` (full, unfiltered scans); any caller that passes an explicit app list always scans exactly those apps regardless of cache state.

## File attachments trigger and OCR ingestion

`Agent Trigger` documents (Doc Event triggers) can declare `file_attachments` — a child table of `{source_type, field_name, child_table}` rows (`huf/huf/doctype/agent_trigger/agent_trigger.json:216`) describing which fields (or child-table fields) on the triggering document hold file URLs. `source_type` is either `"DocField"` (a direct field on the doc) or `"Child Table Field"` (a field inside a child-table row).

At execution time, `run_agent_for_doc()` (`huf/ai/agent/hooks.py`) does the following for each triggered run:

1. Resolves every attached file URL from the configured fields (`huf/ai/agent/hooks.py`), guesses its MIME type, and classifies it as `is_image` (image MIME) or `is_audio` (via `huf.ai.audio_service.is_audio_file`) — images are checked first, so an ambiguous file is never both. Each file's Frappe `File` record `name` is resolved by URL up front (`file_id`) to avoid ambiguous lookups later.
2. Any file that is **neither image nor audio** is routed through `handle_ocr_document(file_id=..., file_url=..., agent_name=...)` (`huf/ai/agent/hooks.py`) inside a dedicated `asyncio` event loop. Successful extractions are concatenated into an `Attached File Content (OCR Extracted):` block (with a `hash:` marker per file) that's appended to the agent's prompt.
3. Any file classified as **audio** is routed through `huf/ai/audio_service.transcribe_audio_file(file_id=..., file_url=..., agent_name=...)` (`huf/ai/agent/hooks.py`) — audio is transcribed via STT, not OCR. Transcripts are appended under a separate `Attached Audio Transcript(s):` block.
4. **Images are not processed by this hook at all** — they're left in the `files` list and passed through to `run_agent_sync(..., files=files, now=True)` (`huf/ai/agent/hooks.py`) for the underlying multimodal call to consume directly.

OCR call exceptions are logged under `Agent Hooks OCR`; unsuccessful OCR results are omitted. Transcription exceptions and unsuccessful transcription results are logged under `Agent Hooks Audio`. These failures do not abort the triggered run.

## Audio, STT, and TTS model routing

TTS and STT each support a tool-call model override, agent-level configuration, and provider defaults. They resolve the selected model's provider differently, so the details below are specific to each path.

### TTS: `_resolve_tts_config` (`huf/ai/handlers/media.py`)

Called by `handle_generate_audio` (`huf/ai/handlers/media.py`).

| Priority | Condition | Model source | API key source |
|---|---|---|---|
| 1 | `model` passed to the `generate_audio` tool call | If it names an `AI Model`, use that model and linked provider; otherwise use the agent's provider to resolve the supplied name | Provider selected for the model |
| 2 | `agent.tts_model` set (`Agent.tts_model`, Link to `AI Model`, `huf/huf/doctype/agent/agent.json:169`) | `AI Model.model_name` via the link | `AI Model → AI Provider` — may be a **different** provider than the agent's main one |
| 3 | Neither set | `_get_default_tts_model(main_provider)` (`huf/ai/handlers/media.py`) | Agent's **main** provider |

Voice precedence depends on the model branch. With a tool-call `model`, the tool-call `voice` wins over the selected provider default. With `agent.tts_model`, `agent.tts_voice` wins, then the selected provider default, then the tool-call voice. With only a provider default model, the tool-call voice wins over the provider default. An explicit TTS AI Model uses its linked provider, so it can differ from the agent's main provider.

### STT: `resolve_stt_config` (`huf/ai/audio_service.py`)

Called (indirectly, via a backward-compatible alias `_resolve_stt_config` in `huf/ai/handlers/media.py`) by `handle_transcribe_audio` (`huf/ai/handlers/media.py`) and by the file-attachment ingestion path (`transcribe_audio_file`, `huf/ai/audio_service.py`).

| Priority | Condition | Model/provider source |
|---|---|---|
| 1 | Explicit `model` param (tool call or ingestion override) | Model looked up by name in `AI Model`; otherwise a provider-prefixed name resolves through `AI Provider.provider_brand` (with Gemini and Vertex aliases), then falls back to the agent provider when available |
| 2 | `agent.stt_model` set (`Agent.stt_model`, Link to `AI Model`, `huf/huf/doctype/agent/agent.json:766`) | Model's own linked provider |
| 3 | Neither set | Prefers an `AI Model` for the agent's provider whose `modalities` includes `Transcription`; if none is available, uses the provider defaults in `huf/ai/audio_service.py` |

## See also

- [`../reference/tools.generated.md`](../reference/tools.generated.md) — the generated registry catalog (Slack, GitHub, Google, ERPNext, etc.), regenerated from `huf/ai/tools/_registry.py` with the v16 bench environment described in its header.
