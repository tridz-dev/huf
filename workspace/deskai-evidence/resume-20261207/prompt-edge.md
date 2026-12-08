# DeskAI Studio authoring evidence — 2026-12-07

Read-only discovery for improving Studio/app generation guidance. This note records the runtime path and supported contracts; it does not change code.

## Runtime prompt and injected context

- DeskAI does not own a fixed system-prompt string. `runtime_api.start_conversation()` queues the configured `Huf DeskAI Settings.default_agent`; the base instructions come from that Agent via `resolve_prompt()` in `huf/ai/agent/integration.py`.
- For stamped DeskAI conversations, `huf/ai/deskai/tools/speed.py:build_agent()` runs before normal prompt assembly. The fast path retains the Agent instructions, reply-language instruction and conversation project instructions. It deliberately omits attached skill instructions, skill prompts, memory injection, and generic chat blocks/tool list (`speed.py` module docstring and `integration.py` prompt assembly around lines 519–537).
- The fast path prefetches the open Studio Page outline for text edits, or relevant template metadata for Web Page requests, into the user turn. The Studio outline is read-only and returns only text-block IDs/text grouped by section (`tools/read_tools.py:deskai_get_context`). It is not a rendered preview.
- Normal agent execution can inject attached skill instructions/system prompts (`integration.py`) and mandatory knowledge (`huf/ai/knowledge/context_builder.py`). That is not dependable Studio guidance on the DeskAI fast path. A DeskAI-specific authoring rule belongs in the configured agent's Instructions, unless the fast path is intentionally changed to include a dedicated prompt source.
- Huf has generic `list_skills`/`load_skill` runtime tools and mandatory knowledge search/injection, but these do not grant Studio functionality. The DeskAI fast path explicitly excludes skill loading. No checked DeskAI contract declares Flow authoring, preview-render, or general Studio block/style editing tools.

## Supported generation paths (from declarations and validators)

### Studio app: editable outline draft

`deskai_propose_studio_app_draft(blueprint)` accepts exactly `{title, slug, pages}`. Each page is `{title, route, intro, sections}`; each section is `{heading, body}`. Limits: 8 pages, 12 sections/page; route slugs and `/` home route required; plain text only with field length caps (`studio_authoring/plan.py:validate_plan`). Apply compiles a fixed native structure: centered max-width 940px content, heading, intro, and vertically spaced sections with h2/body text. Mobile padding/gaps are specified, but there are no AI-supplied colors, arbitrary component types, images, navigation, data bindings, or interactive controls (`studio_authoring/plan.py:compile_page`).

This is an **outline / editable layout draft**, not a data-backed app. It is created only after approval, remains unpublished, and the declared tool says it does not implement bindings or publish (`tools/declarations.py`).

### Native Frappe app: data-backed structure

`deskai_propose_app_blueprint(blueprint)` accepts `{title, role, doctypes, reports}`. It can propose ordered custom DocTypes and fields, Report Builder reports, and a Workspace. Supported field types are `Data`, `Small Text`, `Int`, `Float`, `Date`, `Datetime`, `Check`, `Select`, and `Link`; constraints include max 8 DocTypes, 40 fields/DocType, 12 reports, and 20 columns/report (`app_builder/validation.py`). Workspace shortcuts point to created lists/reports (`app_builder/apply.py`). It is Administrator-only and performs real schema changes on Apply; partial DDL is possible and explicitly reported (`app_builder/api.py`, `app_builder/apply.py`).

This is the supported route for a **data-backed app/workflow**. It does not produce a custom Studio visual design; it creates native forms/lists/reports/workspace.

### Existing Studio page edits and publish

- `deskai_propose_studio_text` changes one literal plain-text block on the currently open Studio Page draft. It requires exact current text or section/block IDs returned by context; it cannot edit layout/style or multiple blocks in one action (`tools/declarations.py`, `tools/propose_tools.py`).
- `deskai_propose_studio_publish` proposes publishing the open page draft; publishing requires a separate approval. Do not call unless the user explicitly asked to publish. A published result may be reported as unverified if the build/live-route check fails (`studio_publish_api.py`).
- The DeskAI contracts distinguish proposal from Apply/confirmation. A proposed or approved outline is not evidence that a page has been rendered, previewed, or published.

### Flow capabilities

The audited DeskAI tool declarations contain no Flow create/edit/validate/publish tool. Huf elsewhere supports Flow graphs, but that must not be represented as a capability of these DeskAI declarations. The generic Flow builder UI/docs are not a DeskAI generation contract.

## Minimal prompt text recommendation

Integration location: Instructions on the Agent selected as `Huf DeskAI Settings.default_agent`, preferably a short DeskAI-specific section in that prompt. This is the instruction source the fast path actually retains. Do not put the rule only in a Skill or Knowledge source unless DeskAI fast-turn assembly is changed and covered by tests.

Proposed text (81 words; approximately 100–115 tokens, model/tokenizer dependent):

> For Studio requests, first choose the right deliverable: a Studio app tool creates an editable, unpublished text outline; the native app blueprint tool creates data-backed DocTypes, reports, and a workspace. Do not describe either as the other. Use only fields and controls supported by the selected tool; do not invent visual previews, bindings, components, interactions, or Flow support. Organize an outline around the user's audience and task: clear page titles, a concise purpose-led intro, and a small ordered set of distinct sections with specific headings and useful copy. State that a draft still needs review; preview and publish are separate actions. Propose publishing only when explicitly requested.

Why this is the minimal useful edge: it cues task-centered hierarchy and non-redundant sections while setting expectations against unsupported visual/control generation. It avoids promising a stronger visual design than the fixed renderer supports. Token cost is one short static addition to the Agent Instructions on every turn using that Agent; the fast path otherwise has no skill prompt budget to rely on.

Potential trim if system-prompt budget is critical: the two sentences about audience, intro and ordered distinct sections are the aesthetics/information-architecture portion. Keep the capability and draft/preview/publish distinctions even if trimming.

## Verification recommendations for a later prompt change

No tests were run during this discovery. If this recommendation is implemented:

1. Add a prompt assembly regression proving the guidance is present in `speed.build_agent()` instructions for a stamped DeskAI Studio creation request; proving only normal `AgentIntegration` assembly includes it is insufficient.
2. Add a paired prompt test for the native app blueprint distinction (DocTypes/reports/workspace versus editable outline), and assert guidance does not name unsupported binding, preview, arbitrary component/style, interaction, or Flow creation tools.
3. Keep existing schema and state-boundary tests in scope: `huf/ai/deskai/tests/test_studio_authoring.py`, `test_app_blueprint_api.py`, `test_studio_publish_api.py`, plus `test_speed.py`. Confirm proposal remains draft/proposal-only and publishing remains an explicit separate operation.
4. For output-quality evaluation, use fixed prompts for a service landing outline and an internal tracking workflow; inspect page/section ordering, copy specificity, and whether the response labels the result as outline or data-backed app. Do not score these as visual preview tests: the current Studio compiler emits a fixed text-block layout.

## Source paths checked

- `huf/ai/agent/integration.py` (prompt resolution and normal skill assembly)
- `huf/ai/deskai/runtime_api.py`, `huf/ai/deskai/tools/speed.py` (DeskAI entry and fast path)
- `huf/ai/deskai/tools/declarations.py`, `propose_tools.py`, `read_tools.py` (tool schemas and behavior)
- `huf/ai/deskai/studio_authoring/plan.py`, `api.py`, `drafts.py` (outline schema, compilation, draft state)
- `huf/ai/deskai/app_builder/validation.py`, `apply.py`, `api.py` (data-backed app contract and apply boundary)
- `huf/ai/deskai/studio_publish_api.py` (separate publish boundary)
- `huf/ai/knowledge/context_builder.py`, `huf/ai/skills/loader.py` (general knowledge/skill mechanisms)
