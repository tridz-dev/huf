# Target 2 (calls HUF API): plan detail, execute, templates

> Part of the huf-app-builder skill: read `SKILL.md` first (it routes you here); this file holds detail that SKILL.md only summarizes.

Read when the Step 1 answer is **Calls HUF** (external service using `/huf/api/v1/*` with a developer API key). Contents: (A) the full Step 2 plan for Target 2, (B) Step 3 Execute, (C) the `templates/target2/` file map. Verify and hand-off: `references/verify-and-handoff.md`. Endpoint and scope facts: `references/api-v1.md`.

## A. Step 2: Plan detail (Target 2)

Present the plan explicitly and wait for go-ahead before executing.

**API scopes the app needs** (full table and routes in `references/api-v1.md`). Enforced today:
- `agents:read` — `GET /agents`, `GET /agents/{id}`
- `agents:run` — `POST /responses` (queue-first; poll `GET /runs/{id}`, or `stream: true` for Run Immediately agents)
- `conversations:read` — conversations, messages, and `GET /runs/{id}`
- `conversations:write` — `POST /conversations`

Reserved (can be minted, but **no endpoints enforce or serve them yet**): `files:read`, `files:write`, `voice:use`, `ocr:use`. Do not plan a Target 2 app around file, voice or OCR calls; say so and offer an in-HUF (Target 1) agent that handles them. The read-only skills catalogue (`GET /skills`, scope `skills:read`) is **[pending: release]**: on `pre-develop` but not on the released branch, so check the target site before relying on it. Everything else (gateway routes, tables, knowledge, flows, decisions, approvals, events, new scopes) is **[planned]** — not callable.

List only the scopes the app actually needs. Approvals: `approvals:decide` for keys is **[planned]**; an external app cannot resume a paused run today.

**Auth facts:** send `X-Huf-Api-Key` (never `Authorization: Bearer`). Key auth is implemented; a key acts as its owner and can only reduce, never extend, the owner's authority. An invalid key is not rejected on its own: it falls through to session auth and returns `401` if there is no session.

**API key scope restriction:**
- Ask: "Should this key be restricted to a specific agent, or should it work with all agents the key holder can access?"
- Agent-restricted keys are narrower and safer for production.

**Client code outline:**
- Sketch which real endpoints the app will call, from `references/api-v1.md` (e.g. `POST /huf/api/v1/responses` with `agent_id` and `input`, then `GET /huf/api/v1/runs/{response_id}`; `POST /huf/api/v1/conversations`). Do not invent routes.
- Note the technology stack; `templates/target2/client.py` is the reference implementation.

**Show the plan and get explicit go-ahead before proceeding to Step 3.**

## B. Step 3: Execute (Target 2)

### API key provisioning

1. **Point the user to Developer Settings** — Do NOT mint keys yourself. Instead, direct the user to Settings → Developer Settings (or the equivalent path on their HUF instance) to create a new HUF API Key.
2. **Specify scopes** — Tell the user which scopes to grant (from Step 2's plan).
3. **Optionally: agent-restrict** — If the plan called for it, tell the user to restrict the key to a specific agent in the key settings.
4. **Key is user-visible-once secret** — The user will see the key once after creation; they must save it immediately. The skill never sees or stores it.

### Scaffold client code

1. **Choose template** — `templates/target2/client.py` is the shipped reference client; for another stack (Node.js, Go, etc.) port it rather than inventing new endpoint shapes.
2. **Replace placeholders** — Fill in:
   - HUF instance URL (e.g., `https://huf.example.com`)
   - Agent ID (if known)
   - API method calls matching the app's planned workflow
3. **Environment variable setup**:
   - Client code MUST read the key from the environment variable `HUF_API_KEY`, never from a literal string or committed config file.
   - Emit `.env.example` with `HUF_API_KEY=` (empty placeholder). The shipped template is `templates/target2/env.example`; rename it to `.env.example` when scaffolding, since hidden files are skipped by Frappe-served skills.
   - Ensure `.env` is in `.gitignore`.

### Never

- Echo a key back into the transcript, even in "here's your curl command" examples.
- Include key material in code snippets or commit history.
- Use a literal or hardcoded key anywhere.

## C. Template map: `templates/target2/`

- `client.py` — Python HTTP client (ping/me/agents/conversations/responses/runs)
- `example_usage.sh` — curl examples, all using `$HUF_API_KEY`
- `SCOPES.md` — scope reference and key-handling notes
- `env.example` — environment variable template (empty value); the user renames it to `.env.example` when scaffolding
- `gitignore.snippet` — the `.env` line to add to the app's `.gitignore`; the user renames it to `.gitignore` or appends the line to an existing one
