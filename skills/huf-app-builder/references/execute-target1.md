# Target 1 (launched from HUF): plan detail, execute, templates

> Part of the huf-app-builder skill: read `SKILL.md` first (it routes you here); this file holds detail that SKILL.md only summarizes.

Read when the Step 1 answer is **Launched from HUF**. Contents: (A) the full Step 2 plan for Target 1, (B) Step 3 Execute, (C) the `templates/target1/` file map. Verify and hand-off: `references/verify-and-handoff.md`.

## A. Step 2: Plan detail (Target 1)

Present the plan explicitly and wait for go-ahead before executing.

**DocTypes to seed:**
- Agent — the main agent record
- Agent Prompt — system prompt and conversation instructions
- Agent Tool Function — any custom tools the agent needs, including one per DocType operation confirmed in App & DocType Discovery (real `reference_doctype`, a `types` value like `Get List`/`Create Document`/`Update Document`, and `required_permission`)
- Knowledge Source — documents, FAQs, or data the agent will reference
- Agent Trigger — optional; how the agent is invoked (manual, scheduled, webhook, etc.)

**Agent capabilities:** List only the non-default fields Step 1's capability answer requires (e.g. `stt_model`+`tts_model` for voice, `image_generation_model` for image gen, `enable_memory`+`memory_policy` for memory). Look them up in `templates/target1/AGENT_CONFIG_REFERENCE.md` — a single indexed table of every relevant `Agent` field, grouped by capability, with type/default/purpose. Do not set fields the plan doesn't call for.

**Messaging, flows and media (only if Step 1 Q8 or Q9 = yes)** — add these rows to the plan; none of them is seedable:
- Gateway (+ WhatsApp Account, credentials entered by the user) — `references/whatsapp-gateway.md`
- WhatsApp templates (Meta approval needed outside the 24h window) — `references/whatsapp-templates.md`
- Flow Definition(s) for deterministic routing — `references/flows-authoring.md`, shape in `templates/target1/flow_definition.json.template`
- Models and provider keys for STT/TTS/image (`stt_model`, `tts_model`, `image_generation_model`, voice reply mode) — `references/models-and-keys.md`, `references/audio-and-media.md`

**Model & Provider selection:**
- Call the live endpoints to list available AI Providers and AI Models from the user's site (see "Model & Provider Suggestion" in `references/models-and-keys.md`).
- Present a pick-list of what's actually configured on their instance, rather than blind recommendations.
- Do not assume or hardcode defaults that may not exist.

**System prompt & knowledge sources — draft the real content, not an outline:**
- Write the actual system prompt text (Agent + Agent Prompt content) the seed file will ship with — full instructions, tone, constraints, what the agent should and shouldn't do — based on Step 1's answers. The user refines it, but hand them a finished draft, not a placeholder like "add your instructions here."
- Wording depends on the audience answer from Step 1:
  - *Personal/internal* → can reference the user's own team, tools, or workflow by name.
  - *Shipping to others* → must read as generic install instructions ("you are an assistant for this workspace's support tickets"), no references to the builder's own org, people, or private systems.
- For knowledge sources: if the user supplied real source material (files/URLs/DocTypes) in Step 1, plan exactly which Knowledge Source records to seed and what each should point at or contain. If they said "none yet," plan the app with no knowledge seed file at all and a clear note for whoever installs it to add their own — do not fabricate placeholder facts as if they were real knowledge content.
- *Shipping to others*: only seed knowledge content that is safe to distribute (generic docs, public reference material, or nothing). Never seed the builder's private/internal documents into an app meant to be installed elsewhere.

**Delivery method — pick one:**
- **SPA deep-link tile (default, recommended)** — The app appears as a tile in HUF's dashboard; clicking it opens the agent in a chat interface. Works today. No gaps. Facts to respect (see `references/platform-surfaces.md` section 4): only `launch_mode: route` is accepted; SPA routes are hard-coded in the host frontend, so a manifest adds a tile but cannot add a page; `permission_method` hides the tile for users it denies but is not an authority check; first-party HUF apps are not manifests (install code seeds their `HUF App` records), so do not model a third-party app on them.
- **Portal page** — The app appears as a page in the HUF portal. Flag two known gaps:
  - Missing per-app `www/` template registry — requires manual setup or a workaround.
  - The manifest accepts `alias`, `is_public`, `agent`, `www_template` and `delivery` (see `ALLOWED_FIELDS`), so put the guest-access and portal values in the manifest. Per-app `www/` template registration still needs manual setup. Emit that step, with the exact values, as a hand-off note.
- **Desk page** — NOT currently supported. The page.js pattern does not exist. Do not offer this without flagging it as unsupported.

If the user chooses **Portal page** or **Desk page**, this skill's HUF-specific plan only decides
*that* delivery — it does not teach the Frappe implementation. Before writing any Frappe code for
that path (portal page templates and routing, or the desk `page.js` pattern once it exists), ask the
user whether their project has its own Frappe framework reference docs to load; this skill does not
ship one. If not, work from the official Frappe framework documentation instead of guessing at
portal/desk API shapes.

**Show the plan and get explicit go-ahead before proceeding to Step 3.**

## B. Step 3: Execute (Target 1)

### Pre-flight checks

Before writing any files:

1. **Seed directory location** — The seed directory MUST be placed at `apps/<myapp>/<myapp>/huf/`. This is the location `find_seed_dirs()` expects. Never create subdirectories under `prompts/`, `tools/`, `agents/`, etc. Scanning is flat and non-recursive; nested files are silently ignored with no error.

2. **Check app_id uniqueness** — Call `huf.ai.apps_api.get_huf_apps()` with the chosen `app_id` to verify it is not already in use. Note: app_id is globally unique across provider apps. A collision does NOT fail loudly; it just leaves a note in the existing app's `sync_error` and the new manifest is dropped. Warn the user if a collision is detected and ask them to choose a different app_id.

### Scaffold files

1. **App manifest** — Create `apps/<myapp>/<myapp>/huf/apps/<app_id>.json` using
   `templates/target1/manifest.json.template` (fields: `manifest_version`, `app_id`, `title`,
   `route`, `description`, `version`, `icon`, `category`, `launch_mode`,
   `required_huf_version`, `permission_method`, `sort_order`, `enabled`, `exposed_tables`).
   Do not invent manifest fields beyond the ones listed above and in `templates/target1/manifest.json.template`.

2. **Seed JSON files** — Create one JSON file per seeded DocType under the seed directory
   (`apps/<myapp>/<myapp>/huf/`), in these flat subdirectories:
   - `agents/<agent_id>.json` — Agent record (`templates/target1/agent.json.template`, plus any capability fields planned in Step 2 — see `templates/target1/AGENT_CONFIG_REFERENCE.md`)
   - `prompts/<prompt_id>.json` — Agent Prompt record (`templates/target1/prompt.json.template`)
   - `tools/<tool_id>.json` — Tool definitions, if any (`templates/target1/tool.json.template`)
   - `knowledge/<knowledge_id>.json` — Knowledge sources, if any (`templates/target1/knowledge.json.template`)
   - `triggers/<trigger_id>.json` — Triggers, if any (`templates/target1/trigger.json.template`)

   Use the templates in `templates/target1/` for the exact structure of each file.

3. **Populate with real content, not placeholders** — the templates give you the field shape; fill
   them with the content drafted and approved in Step 2:
   - `prompts/<prompt_id>.json` gets the actual, finished system prompt text from Step 2 — not
     `"TODO: add instructions"`.
   - `knowledge/<knowledge_id>.json` gets seeded only from real source material the user provided
     (a file, URL, or DocType/Data Table reference confirmed in Step 1). If the user said "none
     yet," skip creating a knowledge seed file rather than inventing one with fabricated content,
     and say so explicitly in the hand-off summary (Step 4).
   - If audience = *shipping to others*, re-check every knowledge source and prompt reference for
     anything that identifies the builder's own org, private docs, or credentials before writing
     the file — that content must not ship inside an installable app.

4. **Agent skills (optional)** — Ship any skills the app wants agents to use at the **repo root**, `apps/<myapp>/skills/<name>/SKILL.md` (the app package folder is not part of this path), separate from the `huf/` seed directory. Frappe Flow's Flow Skill sync lists them from that folder (`flow_skill.py`: `frappe.get_app_source_path(app, "skills")`); Frappe v16.64.0 and later also serve every installed app's `SKILL.md` under its root `skills/` folder (any depth, as long as the frontmatter `name` equals the skill's own directory name, so a nested `skills/<group>/<name>/SKILL.md` is served too) over the MCP endpoint `/api/v2/mcp` as `skill://<app>/<name>/SKILL.md`, through the SEP-2640 `skills/list`, `skills/get`, `resources/read` and `resources/directory/read` methods. This needs System Settings `enable_mcp` on and the user to be a System User or hold a role in `additional_mcp_roles`. The endpoint also accepts only POST, rejects a cross-origin request unless its `Origin` is the site's own or is listed in `allow_cors`, and needs a JSON `Content-Type` and an `Accept` that allows `application/json`. Frappe v16.63 and earlier serve tools only. Frappe enforces these rules on each skill: `SKILL.md` starts with a `---` YAML frontmatter block that is a mapping with string keys and JSON-compatible values; `name` equals the directory name and matches `^[a-z0-9]+(-[a-z0-9]+)*$` (64 characters at most); `description` is 1 to 1024 non-blank characters; `compatibility`, when present, is 1 to 500 non-blank characters; `license` and `allowed-tools` are strings; `metadata` maps strings to strings; symlinks are not followed and hidden files are not served; a skill holds at most 512 files and 16 MiB in total. Huf also scans `<myapp>/skills/<name>/SKILL.md` itself (one folder level, no nesting) and imports each skill as an App Provided skill on install and on every `after_migrate` **[pending: release]**: merged on `pre-develop`, not on the released branch yet, so check the target site's version. The scan never replaces a skill the app declares through `huf_skills` (the hook wins), starts each record with auto-load and publish-over-MCP off, and is off when the site config `huf_app_skill_folders` is `0`. Without the scan, Huf loads app skills only through the `huf_skills` hook in the app's `hooks.py` **[available]**. The hook does **not** take a file path: `function_path` is a dotted path to a function that returns a manifest dict (a wrong value only writes an Error Log entry, so check it). To serve one file to both consumers, add a `manifest()` function that reads the app's root-level `skills/<name>/SKILL.md` and returns the manifest dict:
   ```python
   # hooks.py
   huf_skills = [{"skill_name": "<name>", "function_path": "<myapp>.skills_manifest.manifest"}]

   # <myapp>/skills_manifest.py   (the repo-root skills/ folder sits two levels above this file)
   import os
   from huf.ai.skills.importer import _parse_skill_manifest  # internal helper, indicative only

   _SKILL_DIR = os.path.join(os.path.dirname(__file__), "..", "skills", "<name>")

   def manifest() -> dict:
       m = _parse_skill_manifest(_SKILL_DIR)   # parses SKILL.md frontmatter and body
       m["name"] = "<name>"                   # keep equal to the hook's skill_name
       return m
   ```
   This is the pattern Huf's own `huf/ai/skills/builtin_knowledge.py` uses for its bundled skill. `_parse_skill_manifest` is an internal helper on `pre-develop` (not a public API): treat the snippet as **indicative**, not a stable contract. Check the signature on the target Huf version, or build the dict by hand (`name`, `description`, `instructions`, plus tools). The importer's `check_folder_name` rule compares the folder name with the frontmatter `name` and warns on a mismatch, so name the folder `skills/<name>/` exactly after `name`. If the helper is missing on the target site, ship the manifest dict by hand and say so in the hand-off. Use spec-valid frontmatter: `name` in lowercase-hyphen form (`^[a-z0-9]+(-[a-z0-9]+)*$`, at most 64 characters, matching the folder name), a required `description` of 1024 characters or fewer, and string-only `metadata` values. Huf's skill importer applies the same rules. Verified against Frappe v16 source; re-check on the target bench.

### Sync with HUF

1. **Run sync** — Execute `bench --site <site> execute huf.ai.app_seeding.apps_loader.sync_huf_apps` (or point the user to `POST /api/method/huf.ai.apps_api.sync_huf_apps` if no bench is reachable).
2. **Check sync_status** — Verify that the app and its DocTypes synced successfully. If there are errors, surface them and help the user fix them.
3. **Graceful degradation** — If no live bench is reachable, provide a summary of the files created and tell the user: "Here are the seed files. You can install and migrate them manually using `bench install` and `bench migrate`, or copy them into your app and run the sync yourself."

### Post-sync setup (not seedable)

The app seeder imports only prompts, tools, knowledge, agents and triggers. **Gateway, WhatsApp Account, WhatsApp templates and Flow Definitions are NOT seeded**: create them after sync through the desk or the REST API, using the exact DocType/field/function names in the references (`references/whatsapp-gateway.md`, `references/whatsapp-templates.md`, `references/flows-authoring.md`; example flow: `templates/target1/examples/whatsapp_triage_flow.json`). Never invent a seed folder for them. Credentials (Meta tokens, app secrets) are entered by the user in the desk, never written to files or echoed. For a full worked build see `references/end-to-end-recipes.md`; for known limits see its "Known gaps" section.

**Flow tooling notes.** The offline validator `scripts/validate_flow_examples.py` needs `pip install jsonschema` in a clean venv; pip's `frappe` package breaks it. Flow facts in the references are indicative: verify against the target build (`graph_ir.schema.json`, `validate_flow`) at build time. To ship a flow with an app, deliver the JSON in the app and save it after sync with a post-sync script calling `huf.ai.flow.api.save_flow_definition` (secret generated per site, approval roles checked with `get_approver_roles`, left as Draft): `references/flows-authoring.md` section 7b. Discovery helpers (`get_trigger_doctypes`, `get_trigger_doctype_info`, `get_site_timezone`, `get_approver_roles`, `get_flow_step_labels`, `get_document_sample`, `list_recent_documents`): section 7a.

### Do NOT

- Run `bench new-app <name>`. Assume the Frappe app already exists. If it doesn't, tell the user to run that command themselves as a prerequisite.

## C. Template map: `templates/target1/`

JSON templates for the app manifest and seeded DocTypes (directory `templates/target1/`):
- `README.md` — seed directory layout, sync commands, placeholder conventions
- `AGENT_CONFIG_REFERENCE.md` — indexed table of every capability-relevant `Agent` field (vision, image gen, STT/TTS, context/summarization, reasoning, caching, memory, permissions, etc.)
- `manifest.json.template` — HUF App manifest
- `agent.json.template` — Agent record (model fields are `<AI_PROVIDER>` / `<AI_MODEL_NAME>` placeholders; `allow_guest` is 0)
- `prompt.json.template` — Agent Prompt record
- `tool.json.template` — Agent Tool Function definition
- `knowledge.json.template` — Knowledge Source definition
- `trigger.json.template` — Agent Trigger definition


Additions (read when building flows after sync):

- `flow_definition.json.template` — Flow Definition record; read when creating a flow post-sync
- `examples/whatsapp_triage_flow.json` — working non-LLM triage flow; read when building keyword routing
- `examples/flows/*.json` — six validated flows (CRM follow-up with approval, ERP order routing, webhook to Sheets, scheduled digest, doc-event reaction, gateway reply)

Offline validators (read-only; both live in `scripts/`):

- `scripts/validate_agent_seed.py [--huf-repo <huf checkout>] <seed dir or files>` — read-only check of agent/prompt/tool/knowledge/trigger seeds: keys vs doctype JSON, linked seed names, key-like strings, `allow_guest`
- `scripts/check_icons.py [--sprite <icons.svg>] <json files>` — fail on missing, duplicate or unknown icons in sidebar/workspace/DocType JSON
- `scripts/validate_flow_examples.py --huf-repo <huf checkout> <file>` — validate any flow JSON offline against the Huf schema and validator before saving
