# Studio for Huf agents: plan

Goal: agents create Studio pages, use Studio, and safely work on customized (hand-edited) Studio pages, fast, cheap, deterministically.
Branch `feat/erpnext-setup-playbook`. Read-only research; nothing outside this file was changed.

## 1. Current state

### 1.1 What Huf already ships (the heavy lifting is done)

Authoring is a typed-plan compiler, not free-form block generation. The LLM never writes Studio block JSON.

| Piece | Where | Role |
|---|---|---|
| Typed plan v2 `{version:2, app, pages, bindings, actions}` | `huf/ai/deskai/studio_authoring/validator.py:44` `validate_typed_plan` | Normalizes and checks every reference, field and permission; limits at `:26-29` (8 pages, 12 bindings, 12 actions, 30 rows) |
| Flat provider-safe JSON Schema generated from live registries | `studio_authoring/schema.py:1-14,60-` `plan_schema`, `check_plan` | Reports all structural errors at once with path and allowed values |
| 6 page patterns (work_queue, browse_detail, overview, board, schedule, entry) | `studio_authoring/patterns/__init__.py:15`, `patterns/*.py` | Slots in, expanded blocks out; this is already the "archetype" layer |
| Block modules (page_header, stat_cards, data_table, chart, board, schedule, record_list, tabs, detail_panel, filter_chips, search, action_button, empty_state, heading) | `studio_authoring/blocks/` + `blocks/README.md` | One `validate`+`compile` per kind; adds Studio resources via ctx |
| Plan to Studio compile | `studio_authoring/layout.py:19,32,38`, `plan.py:21-60` | Emits root/body, `componentName`/`componentProps`/`baseStyles`/`mobileStyles`, `Studio Page Resource` rows |
| Draft creation | `studio_authoring/drafts.py:25-103` | Inserts Studio App + Studio Page with `blocks=[]`, `draft_blocks=<compiled>`, `resources`, theme `script` (`theme_sync.js`), custom DocPerm-free |
| Propose/confirm gate | `studio_authoring/api.py:21-65`; `action_claims`; kind `studio_app_draft_create` | Human approval card, one-time approval id bound to the exact plan hash |
| Static quality checks | `quality/checks.py:220` `check_studio_plan` (no browser, no network); render job `quality/render/job.py` | Deterministic findings with `fix` hints |
| Single-text edit of an existing page | `studio_action_api.py:21-60`, `restore/studio_draft.py:34-170` | `studio_draft_text`: exactly one literal text block in `draft_blocks`, optimistic `modified` check |
| Publish | `studio_publish_api.py:37-110,226-300` | Propose then confirm: `page.publish`, build app, HTTP verify of `get_page` blocks sha256 + route 200 + bundle assets, retry with backoff; outcome `published_verified` or `published_unverified`; restore point kept |
| Restore | `restore/studio_restore_api.py:27-206` | Approved rollback to a published snapshot |
| Agent tools | `tools/declarations.py:34-` (`deskai_propose_studio_app_draft`), `tools/propose_tools.py:52,102,132`, `tools/read_tools.py:107-128` (`deskai_get_context` returns Studio outline) | Only 3 Studio tools: app draft, one-text edit, publish |
| Fast turn | `tools/speed.py:1-45,380-395` | Single round, tool subset, prefetch of the open Studio outline, `tool_final` wording without a second model call |
| Theme patch | `patches/v1/studio_theme_script_huf_pages.py:34-50` | Backfills theme script on Huf-owned pages only (marker = Huf components or `Huf Studio Action Spec`); never overwrites a non-empty script |
| Tests | `deskai/tests/test_studio_*.py` (golden plan at `tests/golden/studio_sample_plan*.json`, patterns, publish, access, draft, restore, viz blocks) | Deterministic, no LLM |
| Playbook card | `huf/huf/data/erpnext_playbook/frappe-studio.md` | Says "Not applicable via data tools"; this is now stale/wrong for DeskAI sites |
| Doc | `docs/STUDIO_ONE_PROMPT_BUILD.md` | Root cause of the 8-rejection build: opaque preset action errors; fixed |

### 1.2 Data contract (what is real in Frappe 16 Studio)

From `frappe/studio` (doctypes in `frappe/frappe` develop `frappe/studio/doctype`) and the upstream `studio-app-building` skill (SKILL 8.4 KB, RULES 3 KB, DESIGN 7 KB, ROUTING 1.7 KB):
- `Studio App`: `app_name`, `app_title`, `route` (URL prefix), `app_home`, `is_standard`, `frappe_app`, `router_script`.
- `Studio Page`: `page_name`, `page_title`, `route`, `studio_app`, `draft_blocks` (editor JSON array, one root), `blocks` (published copy), `published`, `allow_guest`, `resources` (child `Studio Page Resource`), `variables` (child), `script` (custom page: bare body; standard/exported page: sibling `.ts` with `setup(context)`), `is_standard`, `frappe_app`.
- Block JSON: `componentId` (unique), `componentName`, `componentProps`, `baseStyles/mobileStyles/tabletStyles`, `componentSlots`, `componentEvents`, `children`; root and containers need `originalElement` (`body`/`div`) or render blank; component blocks must not. Bindings `{{ expr }}` thin; v-model is `{"$type":"variable","name":..}`; espresso tokens only (`var(--ink-*)`).
- Resource types: Document List (`{{ source.data }}`), Document (`{{ source.doc }}`), API Resource; `fields`/`filters` stored as JSON; filters `{"status":["!=","Closed"]}`, multi-value needs `["in",[..]]`.
- Rendering/routing: one vue-router route per published page, name = page title; unpublished draft preview at `/dev/<app_route>` (needs Studio Page read; otherwise 403, see `blocks/README.md` W41 note); published at `/<app_route><page_route>` after a build.
- Upstream already offers an agent skill (`npx skills add .../skills/studio-app-building`), written for coding agents with file access (`watch-studio`, exported `.ts`), not for in-Desk DB-only pages.

### 1.3 Gaps

1. No structural read/edit of an existing customized page. Only `deskai_get_context` outline (capped, `MAX_OUTLINE` in `read_tools.py`) and the single-text-block edit. Agent cannot change a prop, style, resource filter, add/remove a block, or touch `script`/`variables`.
2. `read_tools` outline has no stable block addressing beyond section/text ids; no way to tell Huf-authored (compiled, regenerable) from hand-customized pages. The only marker is Huf components or `Huf Studio Action Spec` (see patch).
3. Create path covers only new apps (`drafts.py:77` rejects an existing slug). No "add a page to an existing app" or "regenerate this Huf page from its plan".
4. The plan is not persisted with the page (only `store_specs`/`store_access`), so a Huf page cannot be re-derived deterministically; editing it means reverse-engineering compiled blocks.
5. Playbook card `frappe-studio.md` contradicts the product, and no Studio skill exists in `huf/ai/skills/builtin` (only `huf_knowledge_skill`); the guidance lives as Python string constants in `tools/speed.py`.

## 2. Cost and non-determinism hotspots

| # | Hotspot | Evidence | Effect |
|---|---|---|---|
| H1 | Tool parameter schema + guidance sent every Studio turn | `schema.py` (12.6 KB source; published JSON schema is a few thousand tokens), `speed.py:48-75` guidance (about 2.5 KB), `design_pack` PREFIX/SUFFIX, `design_context.build_digest` (per-site digest) | Largest fixed input cost; scales with every added block |
| H2 | Reject/repair loop | `tools/session.py:173,204-217` `MAX_AUTHORING_PROPOSALS = 8`; `STUDIO_ONE_PROMPT_BUILD.md` (8 rejections, no proposal) | Each retry resends schema context and full plan; only partly cured by `check_plan` listing all errors |
| H3 | LLM emits the whole plan (bindings, actions, layout) | `declarations.py:48-60` single `blueprint` object param | Output tokens and variance; field names/operators/filters are guessable errors |
| H4 | Two human approvals on a fresh site (native blueprint, then Studio plan), plus a third for publish | `speed.py:56-71` routing guidance, `with_studio_next_step` | Latency; each is a new model turn |
| H5 | Pattern choice is LLM-judged | `tools/pattern_choice.py` shadow-mode Jev policy, 1.5 s budget, flag default off | Non-determinism in archetype selection (small) |
| H6 | Publish verify retries on transient 5xx | `studio_publish_api.py:226-238` (no LLM tokens; wall-clock only) | Time, not tokens; correctly deterministic |
| H7 | Reading a customized page = whole JSON in context | no compact read path; `draft_blocks` can be tens of KB | Unbounded input cost on edits |
| H8 | Studio Settings AI assistant (OpenRouter) is a second, uncontrolled LLM path | `studio.md` | Avoid; do not route agents there |

Deterministic already: validation, compile, golden tests, quality checks, publish verify, restore. Non-deterministic: plan content, pattern choice, wording.

## 3. Recommended design

Principle: the LLM fills a small, validated parameter JSON; code does everything else. Move guidance out of Python strings into one skill plus short cards so it is loaded on demand, not every turn.

### 3.1 Mix of primitives (decision per need)

| Need | Primitive | Why |
|---|---|---|
| Know when/how to use Studio, routes, preconditions, pitfalls | Knowledge cards (short, `card_id` lookup, same format as `erpnext_playbook`) | Cheap, FTS hits first try, no schema overhead |
| Decision rule + card index + when to call which tool | One compact Skill `huf-studio` (instructions about 1.2 KB + card index) | Loaded only for Studio intents; replaces `STUDIO_*_GUIDANCE` constants over time |
| Create / edit / publish with permissions and human approval | DeskAI actions (existing propose/confirm pairs) plus new ones below | Already audited, approval-bound, idempotent via `action_claims`; this is the right layer |
| Expand an archetype into blocks, validate, quality-check | Plain Python (patterns + validator + `check_studio_plan`) behind the tool | Zero tokens |
| create to validate to publish chain | Not a Flow, not a Procedure (v1) | Every write step needs a human approval card, and Procedure/Flow runs are unattended; a runtime that must pause for DeskAI approvals adds state without saving tokens. Chain is the single `deskai_propose_*` tool that validates internally. Revisit a Procedure only for a read-only chain "inspect page, report quality findings" (step type is a safe fit, `is_read_only`) |
| Bulk re-theme/regenerate many pages | Flow or patch (not agent) | Mirrors `studio_theme_script_huf_pages.py` |

### 3.2 Archetype templates with a tiny param JSON

Today a pattern still requires the LLM to produce `bindings`, `actions`, `app`, `pages` around slots. Add a thin front door `deskai_propose_studio_page` taking a minimal param JSON (about 10-25 lines) and compiling it to a v2 plan in code:

```json
{"app":"existing-slug|new:<title>","archetype":"work_queue|browse_detail|overview|board|schedule|entry",
 "route":"/open-loans","title":"Open loans","doctype":"Loan",
 "fields":["book","borrower","due_date","status"],"filters":[["status","=","Open"]],
 "group_by":"status","primary_action":{"kind":"set_field","field":"status","to":"Returned"}}
```
Code resolves defaults (sort, limit, navigation sidebar, badge on status, empty-state CTA, stat cards from Select counts), builds bindings/actions, runs `validate_typed_plan` + `check_studio_plan`, and returns the same approval card. Raw v2 plan stays available for multi-page apps. Archetype table (code constant, not prompt): list = work_queue, form = entry, dashboard = overview, kanban = board, calendar = schedule, master-detail = browse_detail.

Field names are resolved server side: accept labels or fieldnames, fuzzy-match against `field_map` (permission aware), and return one corrective error naming valid fields (extends the fix from `STUDIO_ONE_PROMPT_BUILD.md`).

### 3.3 Persist the plan (enables safe edits)

Store the normalized param JSON (plus plan hash) on the page, e.g. in a `Huf Studio Page Plan` child/linked row keyed by Studio Page name (reuse `Huf Studio Action Spec` patterns). Then:
- Huf-authored page (plan present, compiled blocks hash unchanged): edit = change param JSON, recompile, same approval card. Deterministic and tiny.
- Customized page (hash differs or no plan): treated as hand-owned. Never regenerate; only patch operations below.

### 3.4 Editing an existing customized page: read first, patch narrowly

New read tool `deskai_read_studio_page(page, path?, depth?)` (read-only, no approval): returns a compact tree of `{id, name, props_summary, children}` with budget (e.g. 4 KB), a `provenance` flag (`huf_plan|customized`), resource list, variable names, script length, and `modified`. Full JSON of one subtree on request by `componentId`.
New action `studio_draft_patch` (same propose/confirm pattern as `studio_draft_text`): list of ops `{op: set_prop|set_style|set_text|set_filter|remove|insert, target: componentId, ...}` with allowlisted ops, token-only styles, no `script`, no `{{ }}` beyond thin accessors, `known_modified` optimistic lock, tree validity check (`_valid_tree`, `originalElement` rule), and a diff in the approval card. Scripts and `router_script` stay human-only (security). Every patch writes `draft_blocks` only; publish stays separate.

### 3.5 Skill and knowledge cards

Skill `huf-studio` (about 1.2 KB, instructions only; tools from DeskAI toolset): decision rule (new page vs edit; native blueprint first if DocType missing; never publish unless asked; read before edit; one approval at a time).
Cards under `huf/huf/data/erpnext_playbook/` (new files, each <= 2.5 KB; another worker owns existing cards/seed, so land these after that merge):
1. `studio-overview` (replaces stale `frappe-studio`: what DeskAI can do, routes `/studio`, `/dev/<app>`, `/<app>`)
2. `studio-archetypes` (6 archetypes, param JSON, when to pick which)
3. `studio-block-catalog` (our 14 block kinds plus Studio component names, one line each)
4. `studio-data-binding` (Document List/Document resources, `source.data`, filter forms, thin `{{ }}`)
5. `studio-edit-customized-page` (read first, provenance, allowed patch ops, what is human-only)
6. `studio-publish-verify` (propose, confirm, build, served sha256, `published_unverified` meaning, restore)
7. `studio-permissions-preview` (Studio Page read for `/dev`, guest rules, data still obeys DocType perms)
8. `studio-errors-fixes` (top rejection messages and the one-line fix, mined from tests/logs)
9. `studio-theme-and-design` (espresso tokens only, sentence case, one primary action, mobile)
Keep `huf/ai/deskai/studio_authoring/blocks/README.md` as the source of truth; generate cards 3 and 4 from the registry in a test so they cannot drift.

### 3.6 Model tiering

| Step | Model |
|---|---|
| Intent routing (studio vs native, new vs edit) | Regex already in `speed.py`; keep, no model |
| Fill archetype param JSON | Haiku-class (small schema, <= 25 lines) |
| Multi-page app with custom layout, or ambiguous requests | Sonnet |
| Structural patch on a customized page | Sonnet (reads subtree, emits ops) |
| Result wording | None: `tool_final` (already) |
| Review, security of patch ops | Opus once, at design review only |

### 3.7 Token trims

- Publish only the param-schema for `deskai_propose_studio_page` (about 15 properties, no nested blocks); keep the big v2 schema on the legacy tool and offer it only on "multi-page/custom layout" intent.
- Move `STUDIO_*_GUIDANCE`, `SEMANTIC_GUIDANCE` into the skill, injected only when intent matches; drop duplicates already enforced by the validator.
- Error messages already list valid values; cap repairs at 3 (not 8) for the param tool, since errors become one-shot fixable.

## 4. Task graph

| id | Task | File scope | Deps | Model | Acceptance |
|---|---|---|---|---|---|
| S1 | Baseline harness: 12 fixed prompts (4 archetypes x 3 DocTypes) replayed against the live tool path; record input/output tokens, rejections, outcome | new `huf/ai/deskai/tests/studio_bench/` (prompts, runner, results JSON) | none | Sonnet | Reproducible report; baseline numbers committed |
| S2 | Archetype compiler: param JSON to v2 plan in code, field fuzzy resolve | new `studio_authoring/archetypes.py`, tests `test_studio_archetypes.py` | none | Sonnet | Each archetype golden-tested; unknown field error names valid fields |
| S3 | New tool `deskai_propose_studio_page` + declaration + routing in `speed.py` | `tools/propose_tools.py`, `tools/declarations.py`, `tools/speed.py` | S2 | Haiku (mechanical wiring) | Same approval/quality path as app draft; existing tests green |
| S4 | Persist plan + provenance (hash) with page; backfill none | `studio_authoring/drafts.py`, new doctype or child, patch | S2 | Sonnet | Recompile of stored plan reproduces `draft_blocks` byte-identical (golden) |
| S5 | `deskai_read_studio_page` compact tree read | `tools/read_tools.py`, `tools/declarations.py` | none | Haiku | 4 KB budget enforced; provenance flag correct on Huf and hand pages; no write |
| S6 | `studio_draft_patch` propose/confirm with allowlisted ops | new `studio_patch_api.py`, `restore/studio_draft.py` helpers, `action_registry.py`, policy settings | S5 | Sonnet | Rejects scripts, raw colors, bad tree, stale `modified`; diff in card; tests per op |
| S7 | "Add page to existing app" path | `studio_authoring/drafts.py`, `api.py` | S2,S4 | Sonnet | Slug conflict no longer blocks when `app` is existing and owned; permission checks |
| S8 | Skill `huf-studio` + move guidance out of constants | `huf/ai/skills/builtin/` or seed, `tools/speed.py` | S3 | Haiku | Token delta measured; behavior unchanged on S1 prompts |
| S9 | Cards 1-9 + index; fix stale `frappe-studio` | `huf/huf/data/erpnext_playbook/studio-*.md`, `INDEX.md` (coordinate with seed owner) | S2,S5,S6 | Haiku (drafts), Sonnet (review) | Each <= 2.5 KB; test regenerates 3 and 4 from registries |
| S10 | Error-message audit from S1 failures | block/pattern/validator messages | S1 | Haiku | Top 5 rejection classes get message naming fix |
| S11 | Live verification on a bench (create, edit customized, publish, restore) | no code, results doc | S3,S6,S8 | Sonnet | All 12 prompts plus 3 customized-page edits pass |
| S12 | Opus adversarial review (patch ops injection, guest pages, permission bypass) | read-only | S6,S7 | Opus | Findings fixed or recorded |

Order: S1, S2, S5 in parallel; then S3, S4, S6; then S7, S8, S10; S9; S11; S12. Disjoint file scopes except `tools/*` (S3, S5, S8 serialize or use worktrees).

## 5. Measurable acceptance

Measured by S1 on the same prompts before and after, with one fixed model per tier.

| Metric | Target |
|---|---|
| Input+output tokens per new page build (Haiku-class, archetype tool) | <= 40% of S1 baseline; first-round input <= 4k tokens |
| Rejections before first valid proposal | median 0, p90 <= 1 (baseline: up to 8) |
| First-proposal success on 12 prompts | >= 11/12; 12/12 within 2 proposals |
| Customized-page edit (3 patch scenarios: change prop, add filter, remove block): tokens | <= 6k total; 3/3 correct and untouched siblings byte-identical |
| Determinism | Same param JSON gives identical `draft_blocks` sha256 across 5 runs; stored-plan recompile identical |
| Publish verify | 12/12 `published_verified` on a bench with build; restore returns to prior sha |
| Safety | 0 patches accepted that touch `script`, raw HTML, raw colors, or stale `modified` (negative tests) |
| Cards | Each <= 2.5 KB; `knowledge_search("studio-archetypes")` returns that card first |

## 6. Risks and open questions

- Studio is DB-backed for custom apps and file-backed for exported standard apps; patch ops must refuse `is_standard` pages (edits belong in files, `watch-studio`).
- Frappe version drift (Studio moved into the framework in 2026): gate on `get_page` presence as `studio_draft._preview_supported` does.
- Persisting the plan adds a doctype and migration; alternative is a hash plus JSON in an existing Huf spec row.
- Upstream skill content is useful for cards 3-5 but assumes a coding agent with file access; condense, do not copy verbatim.
