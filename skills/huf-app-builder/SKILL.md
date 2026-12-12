---
name: huf-app-builder
description: Use when the user wants to build, scaffold or extend an app or agent on the HUF platform, either a HUF App seeded inside a Frappe bench (agents, prompts, tools, knowledge, flows, WhatsApp/gateways, SPA tile or portal delivery) or an external service (web app, CLI, chatbot) that calls HUF over the /huf/api/v1/* REST API with a developer API key. Use when asked to "build a HUF app", "create an agent app for HUF", "scaffold a HUF integration", "make an app that talks to the HUF API", "seed a HUF agent", or "add a WhatsApp/voice/flow agent to HUF". Runs a Discover, Plan, Execute, Verify workflow and loads detailed references on demand.
---

# HUF App Builder Skill

## Overview

This skill guides building one of two HUF app architectures:

1. **Target 1 (Launched from HUF)**: A HUF App seeded inside a Frappe bench, with an Agent, Agent Prompt, Knowledge Sources, and Tools. Delivered via SPA deep-link tile (default, works today) or portal page (has gaps).
2. **Target 2 (Calls HUF API)**: An external service (web app, CLI, chatbot, etc.) that makes REST calls to `/huf/api/v1/*` with a developer API key.

The flow is always the same: **Discover → Plan → Execute → Verify**.

**How this skill is organized (progressive disclosure).** This file holds Discover, a compact Plan, the Hard Constraints and a routing table. Everything else is read on demand: Execute and the full plan detail live in `references/execute-target1.md` or `references/execute-target2.md` (only the one that applies), Verify in `references/verify-and-handoff.md`, and capability depth in the other `references/` files (see "Reference Templates"). The Hard Constraints always apply, whichever reference you are in.

---

## Step 1: Discover

Ask the user the following questions. Use bench detection only to pre-fill a suggested answer; never skip the question.

1. **What is this app about?** — What problem does it solve? Who will use it?
2. **UI requirements** — Does this app need its own user interface, or is it agent-only (background worker, API service)?
3. **Launch model** — This is the fork question: **"Does this app need to be *launched from* HUF, or does it just need to *call* HUF?"**
   - *Launched from HUF* → seeded inside the bench, appears as a tile or page in HUF, Agent runs inside HUF (Target 1)
   - *Calls HUF* → external service, runs somewhere else, calls HUF's API as a client (Target 2)
4. **Audience** — **"Is this for your own use (personal/internal), or are you building it to ship as an app for other people to install?"**
   - *Personal/internal* → single tenant, one team/site. The system prompt and knowledge sources can be specific and even reference this user's own data, docs, or workflow. No need to generalize.
   - *Shipping to others* → the app will be installed on sites you don't control. The system prompt must read as instructions for a generic install, not "you, the builder." Knowledge sources must be either generic reference material the user actually supplies (and confirms is safe to distribute), or no seeded knowledge at all, with instructions for each installer to add their own — never the builder's own private docs, credentials, or site-specific data, and never generic-sounding content you wrote yourself.
   This answer changes how Step 2 drafts the prompt and the knowledge plan.
5. **Knowledge sources** — If the agent needs grounding (FAQs, product docs, a wiki, past tickets, a schema, etc.), ask what the source material actually is: files the user has locally, URLs, existing Frappe DocTypes/Data Tables, or "none yet." Don't invent knowledge content — either the user supplies real source material to seed, or the app ships with no seeded knowledge and a note that the installer adds their own.
6. **Capabilities (Target 1 only)** — Ask, as one bundled question, which of these the agent needs: **vision/document upload, image generation, voice (STT/TTS), custom context/summarization strategy, reasoning control, prompt caching, memory, or code execution/SSH tools.** Don't assume "just a chat prompt" — these are real, common Agent fields (see `templates/target1/AGENT_CONFIG_REFERENCE.md`), not add-ons. Skip any group the user doesn't need; every field in that reference defaults to off/unset if you never touch it.
7. **Other installed apps (Target 1 only)** — Ask: **"Does this agent need to read or write data in another installed app — CRM, ERPNext, HR, etc.?"** If yes, run App & DocType Discovery (below) before planning tools, rather than guessing DocType/field names from general Frappe/ERPNext knowledge.

8. **Which HUF capabilities does the app use?** — Ask as one bundled question: **gateways/messaging channel, decision runtime (JEV), skills, data tables, knowledge, flows, approvals, external API.** For each "yes", read the matching reference before planning and respect its availability tags:
   - gateways / WhatsApp / Telegram / Slack / Email → `references/gateways-and-whatsapp.md`
   - decision runtime (JEV) → `references/decision-runtime-jev.md`
   - skills, data tables, knowledge, flows, approvals, memory, MCP, artifacts → `references/platform-surfaces.md`
   - external API (Target 2) → `references/api-v1.md` (endpoints and scopes that exist today; the Target 2 plan steps are in `references/execute-target2.md`)

   Ask each reference's own "decision questions" only for the capabilities the user said yes to.
9. **Flows, voice and media depth (Target 1 only)** — Ask: **"Should the agent talk to people on a messaging channel (WhatsApp), do any steps need to be deterministic (keyword routing, canned replies, no LLM), and does it handle voice/audio/images/documents?"** If yes to any, read the matching reference in "Reference Templates" below (WhatsApp operations -> `references/whatsapp-gateway.md`, after `references/gateways-and-whatsapp.md`; outside the 24h window -> `references/whatsapp-templates.md`; non-LLM and building, testing and publishing any flow -> `references/flows-authoring.md` (`references/flows.md` is pre-develop only; do not use it on builds that have `huf/ai/flow/`); voice/media -> `references/audio-and-media.md`; worked builds -> `references/end-to-end-recipes.md`).

10. **Users, keys and spend (Target 1 only)** — Ask as one bundled question: **"Which roles will use this app, who enters the provider keys (the site owner, in the UI), and what spend limit should it run under?"** The answers go into the plan and the app README as owner decisions; you do not act on them yourself. Read `references/users-roles-permissions.md`, `references/usage-and-limits.md` and (if the agent needs grounding) `references/knowledge-and-skills.md` before planning.

### Availability tags

Every capability in `references/` carries a tag. **[available]** works today on the released branch; **[pending: PR]** exists only in an unmerged PR/branch (e.g. the WhatsApp bridge, `tridz-dev/huf` PR #806); **[pending: release]** merged on `pre-develop` but not on the released branch yet; **[experimental/shadow]** built but off by default or unmerged; **[planned]** designed, not built.

- Never plan on a **[planned]**, **[pending]** or **[experimental]** capability without telling the user, and offer the supported alternative the reference gives (e.g. a normal Agent with structured output instead of JEV).
- Never seed gateways, `Integration Settings`, credentials, secrets, sender ids or phone numbers. The app ships the target Agent/Flow; the installer creates and enables the Gateway.

If the user is working in a Frappe bench directory, suggest "This looks like you have a bench. Are you seeding this app inside it?" — but still ask; never assume.

### App & DocType Discovery (only if Q7 = yes)

1. **List installed apps** — `bench --site <site> list-apps` (or, no bench access: ask the user which apps are installed).
2. **List an app's DocTypes** — Its modules: `bench --site <site> execute frappe.get_all --kwargs '{"doctype": "Module Def", "filters": {"app_name": "<app>"}, "pluck": "name"}'`; then its DocTypes: same call with `{"doctype": "DocType", "filters": {"module": ["in", [<those modules>]]}, "pluck": "name"}` (or `GET /api/method/frappe.client.get_list`). Ask the user which specific DocTypes matter (e.g. CRM → `CRM Lead`, `CRM Deal`; ERPNext → `Sales Invoice`, `Customer`, `Item`) rather than enumerating everything.
3. **Get real field names** — Before seeding any tool referencing a DocType, check its meta (`GET /api/resource/DocType/<name>` or `frappe.get_meta("<name>")`) for actual fieldnames. Do not guess ERPNext/CRM field names from general knowledge — schemas vary by version and customization.
4. **No live bench/site reachable** — Don't guess. Ask the user to name the exact app, DocType(s), and fields to target.

---

## Step 2: Plan

Present the plan explicitly and **wait for explicit go-ahead before Step 3**. Full plan detail per target (read it before drafting): Target 1 in `references/execute-target1.md` section A, Target 2 in `references/execute-target2.md` section A.

### Target 1 (Launched from HUF)

The plan lists:
- **DocTypes to seed**: Agent, Agent Prompt, Agent Tool Function (one per confirmed DocType operation), Knowledge Source, Agent Trigger (optional).
- **Agent capabilities**: only the non-default fields Step 1 requires, looked up in `templates/target1/AGENT_CONFIG_REFERENCE.md`. Set nothing else.
- **Not seedable** (only if Q8/Q9 = yes): Gateway (+ WhatsApp Account), WhatsApp templates, Flow Definition(s), STT/TTS/image models. Detail in the matching references.
- **Model & provider**: a pick-list from the user's live site, never a hardcoded default (`references/models-and-keys.md`, "Model & Provider Suggestion").
- **System prompt & knowledge**: a finished draft of the real prompt text, not an outline; wording follows the audience answer (generic install instructions if shipping to others). Seed knowledge only from real material the user supplied, otherwise none.
- **Delivery method**: **SPA deep-link tile** (default, works today), **Portal page** (two known gaps, detail in the reference), or **Desk page** (NOT supported: flag it, never offer it silently). For portal or desk, this skill does not teach the Frappe implementation: ask for the user's Frappe reference docs or use the official Frappe documentation.

### Target 2 (Calls HUF API)

The plan lists:
- **API scopes**: only those the app needs. Enforced today: `agents:read`, `agents:run`, `conversations:read`, `conversations:write`. `files:*`, `voice:use`, `ocr:use` can be minted but nothing serves them: offer a Target 1 agent instead. `skills:read` (read-only skills catalogue) is **[pending: release]**: on `pre-develop`, not on the released branch. Everything else is **[planned]**. Table and routes: `references/api-v1.md`.
- **Auth**: send `X-Huf-Api-Key` (never `Authorization: Bearer`). Ask whether the key should be restricted to one agent (narrower, safer for production).
- **Client outline**: real endpoints only, from `references/api-v1.md`; `templates/target2/client.py` is the reference implementation.

---

## Step 3: Execute

Only after the go-ahead. Read the one file for the chosen target before writing anything:
- **Target 1** → `references/execute-target1.md` section B: seed directory `apps/<myapp>/<myapp>/huf/` (flat, non-recursive), app_id uniqueness check, manifest and seed JSON from `templates/target1/`, real content only, sync with HUF, post-sync setup for what is not seedable. Never run `bench new-app`.
- **Target 2** → `references/execute-target2.md` section B: the user mints the key in Developer Settings (you never see or store it), scaffold from `templates/target2/client.py`, read the key from `HUF_API_KEY` only. Ship `env.example` (the user renames it to `.env.example` when scaffolding) and add `.env` to `.gitignore` using `gitignore.snippet` (the user renames it to `.gitignore`, or appends its line to an existing one).

## Step 4: Verify & Hand Off

Read `references/verify-and-handoff.md` when Execute is done: for Target 1 confirm sync, run `scripts/validate_agent_seed.py`, test one agent turn, validate flows and gateways if used, then summarize; for Target 2 test `GET /huf/api/v1/ping`, then `GET /huf/api/v1/me` with `$HUF_API_KEY` (only `/me` proves the key), then summarize. For problems, `references/testing-and-pitfalls.md`.

---

## Hard Constraints (Must NOT Do)

- **Do not silently choose Desk-page delivery.** If the user asks for a Desk page, flag it as not currently supported and ask them to choose SPA tile or portal page instead. Never seed a Desk page without their explicit acknowledgment that it's unsupported.
- **Do not write API keys or secrets to disk** after creation. Never echo back a key in the transcript, logs, or client code. The user generates the key in Developer Settings; the skill references it via `$HUF_API_KEY` environment variable only.
- **Do not assume bench access.** The app may be seeded outside a bench (e.g., user clones the app repo to a different machine). Provide graceful degradation: "If you have a bench, run [command]. Otherwise, here are the files; copy them to your bench and run migrate yourself."
- **Target 2 client code must never contain a literal key.** Every code example must use `$HUF_API_KEY` or `process.env.HUF_API_KEY` or the language equivalent. Do not provide a curl snippet like `curl -H "X-Huf-Api-Key: sk-..." ...`. Use `curl -H "X-Huf-Api-Key: $HUF_API_KEY" ...` instead.
- **Do not plan on unavailable capabilities silently.** Anything tagged [planned], [pending: PR] or [experimental/shadow] in `references/` must be disclosed to the user with the supported alternative. The Decision Runtime (JEV) is not safely usable by apps today.
- **Do not seed gateways, `Integration Settings`, credentials, tokens, sender ids or phone numbers.** The installer creates and enables the Gateway; its `execution_user` is never Administrator or a real person.
- **Do not seed fabricated knowledge content.** A Knowledge Source seed file must come from real material the user supplied (a file, URL, or DocType/Data Table). If they have none yet, ship without a knowledge seed rather than inventing plausible-sounding facts.
- **Do not guess another app's DocType or field names.** For a tool that reads/writes CRM, ERPNext, HR, etc., confirm the real DocType and field names via App & DocType Discovery (its live meta) before seeding — schemas vary by version/customization, and "well-known" ERPNext field names are not a substitute for checking the actual site.
- **If audience = shipping to others, do not seed the builder's private material.** No personal/internal docs, credentials, org-specific references, or site-specific data in an app meant to be installed on someone else's site. The system prompt must read as generic install instructions, not "you, the builder."

- **Never, without explicit owner approval in chat (per action):** write or print an AI Provider `api_key` (Password field), a pgvector password, or any gateway/WhatsApp/Telegram secret; call `stash_secret` (gateway credential entry only, `huf/ai/secrets/__init__.py:55`); create or change a User, Huf User Role or Frappe User Permission; create or update a Huf Role or grant any capability; grant System Manager or Huf Admin, or the capabilities `roles.manage`, `users.*`, `developer.keys.manage`, `execution.*`, `code_execution.run`, `ssh.*`, `docker.run`, `system.*`; change Agent Settings spend cap or limits, or Execution Profiles; set `allow_guest` to 1. Keys and passwords are a human step in the UI: never ask for one in chat and never unmask a Password field with `get_password`. Details: `references/users-roles-permissions.md`, `references/models-and-keys.md`, `references/usage-and-limits.md`, `references/knowledge-and-skills.md`.

---

## Reference Templates

Starting-point JSON schemas and code templates are in this skill's `templates/`; capability references are in `references/`. Read only what the Step 1 answers need, and do not invent structures. Every file below opens with a "Part of the huf-app-builder skill" line.

**Read when (references):**

| File | Read when |
|---|---|
| `references/execute-target1.md` | Target 1: before Step 2 drafting and all of Step 3 (also holds the `templates/target1/` map, incl. `scripts/validate_agent_seed.py` and `scripts/validate_flow_examples.py`) |
| `references/execute-target2.md` | Target 2: before Step 2 drafting and all of Step 3 (also holds the `templates/target2/` map) |
| `references/verify-and-handoff.md` | Step 4, for either target |
| `references/api-v1.md` | Target 2, or any call to the external API: routes, scopes, auth, errors |
| `references/platform-surfaces.md` | Planning skills, data tables, knowledge, flows, approvals, memory, MCP, artifacts; manifest rules; delivery facts |
| `references/gateways-and-whatsapp.md` | The app needs a messaging channel (WhatsApp, Telegram, Slack, Email): admission policies, `execution_user`, what not to seed |
| `references/whatsapp-gateway.md` | Agent or flow talks on WhatsApp: gateway setup, tokens, pairing, 24h window, send actions, health (after the file above) |
| `references/whatsapp-templates.md` | Sending outside the 24h window, creating templates, Meta's MCP |
| `references/flows-authoring.md` | **BEFORE creating any Flow Definition**, and for any non-LLM step: triggers, node types, draft vs publish validation, test runs, debugging, safety |
| `references/flows.md` | PRE-DEVELOP ONLY: not for builds that have `huf/ai/flow/`; use `flows-authoring.md` |
| `references/decision-runtime-jev.md` | The app wants routing, classification or gating inside an agent (JEV status and the supported alternative) |
| `references/audio-and-media.md` | Voice, audio, images or documents inbound or outbound |
| `references/models-and-keys.md` | Choosing the agent model/provider (Step 2 pick-list), STT/TTS/image models and provider keys, who writes what |
| `references/users-roles-permissions.md` | The app needs users, roles or capabilities (default roles, owner-run commands, agent limits) |
| `references/usage-and-limits.md` | The owner cares about cost: run budget, per-agent limits, Agent Run cost, analytics |
| `references/knowledge-and-skills.md` | The agent needs knowledge or skills: SQLite FTS seed, `test_search`, uploads, prompt versioning |
| `references/end-to-end-recipes.md` | Full worked builds (triage flow, voice replies, template notification) and known gaps |
| `references/testing-and-pitfalls.md` | Before verifying, or when something misbehaves (fake graph, live smoke, pitfalls) |
| `references/app-icons.md` | The app has workspaces, sidebars, DocTypes, reports or desktop icons: unique Lucide icon rules and the fields to set (run `scripts/check_icons.py`) |

**Templates and scripts:** `templates/target1/` (manifest, agent, prompt, tool, knowledge, trigger and `flow_definition.json.template`, `README.md`, `AGENT_CONFIG_REFERENCE.md`, `examples/whatsapp_triage_flow.json`, `examples/flows/*.json`) and `templates/target2/` (`client.py`, `example_usage.sh`, `SCOPES.md`, `env.example`, `gitignore.snippet`; the user renames the last two when scaffolding) are described file by file in the two execute references. `scripts/check_icons.py [--sprite <icons.svg>] <json files>` fails on missing, duplicate or unknown icons, and `scripts/validate_agent_seed.py [--huf-repo <huf checkout>] <seed dir or files>` and `scripts/validate_flow_examples.py --huf-repo <huf checkout> <file>` are read-only offline validators.
