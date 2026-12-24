# Page authoring over MCP

An external coding agent can build Frappe Studio pages (signed-in internal tools) and Frappe Builder pages (public website) through Huf's MCP endpoint. The agent does the thinking. Huf supplies the guide, the compiler, the checks, the permissions and the approval.

**No model key is needed in Huf.** The agent brings its own model. No AI Provider, Agent or Flow has to exist on the site, and none is created. The *Huf access key* below only identifies a user; it never reaches a model vendor.

## Connect

1. Turn it on for the site. It is off by default and independent of the published-capability and skill flags.

   ```bash
   bench --site <site> set-config huf_mcp_page_authoring 1
   ```

2. Make a dedicated user for the agent, with only the roles its pages need (Website Manager for Builder; System Manager for a new Studio app). Sign in to Huf as that user. In Settings, open API keys, create a key and press **Coding agent**. That selects `mcp:read`, `pages:read`, `pages:write` and `pages:publish`. Set an expiry. The key is shown once.

3. Add the server to the client. Any client that speaks MCP over streamable HTTP and can send a header works.

   ```json
   {"mcpServers": {"huf": {"type": "http", "url": "https://<site>/huf/api/v1/mcp",
     "headers": {"X-Huf-Api-Key": "${HUF_API_KEY}"}}}}
   ```

   Command-line clients usually take the same three facts:

   ```bash
   <client> mcp add --transport http huf https://<site>/huf/api/v1/mcp --header "X-Huf-Api-Key: $HUF_API_KEY"
   ```

   Whether `${VAR}` is expanded depends on the client. Do not put the key in the URL or in `Authorization`: Frappe reads that header first.

4. Test it.

   ```bash
   curl -s https://<site>/huf/api/v1/mcp -H "X-Huf-Api-Key: $HUF_API_KEY" -H 'Content-Type: application/json' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"huf_page_guide","arguments":{"surface":"studio"}}}'
   ```

Then ask the agent for a page. `initialize` tells it to read `huf_page_guide` first.

## Tools

Every tool takes `surface`: `studio` or `builder`. The two return the same shapes.

| Tool | Scope | What it does |
|---|---|---|
| `huf_page_guide` | `pages:read` | One screen: workflow, archetypes, spec keys, example. `doctypes` adds their fields and the site's pages. `topics` gives several cards |
| `huf_page_inspect` | `pages:read` | DocTypes and fields the user may read, existing apps, pages and routes |
| `huf_page_validate` | `pages:read` | Dry run of create |
| `huf_page_create` | `pages:write` | Compiles a spec and saves an unpublished draft. Needs an `idempotency_key` |
| `huf_page_read` | `pages:read` | Outline with block ids and the `revision` |
| `huf_page_patch` | `pages:write` | Up to 20 ops on a draft, all or nothing, bound to a `revision` |
| `huf_page_check` | `pages:read` | Findings, whether the data loads, publish and build state |
| `huf_page_publish` | `pages:publish` | Asks for approval, then publishes the approved draft |

The usual path is two calls: guide with `doctypes`, then create. Create validates first and its answer includes the render and data check (`check: false` skips that), so validate and check are optional. `publish: true` on create or patch also opens the publish approval. It needs `pages:publish`, and still nothing goes live before a person approves. `huf_page_publish` with `approval_id` and `wait_seconds` (up to 20) waits for the decision without holding a database lock; one call per credential can wait at a time.

A refused call has `isError: true` and one JSON text block:

```json
{"error": {"code": "invalid_spec", "message": "1 problem(s). Fix all of them and call again.", "errors": [
  {"path": "fields[1]", "code": "unknown_field", "message": "unknown field 'deadline' on Service Request.",
   "allowed": ["subject", "status", "due_date"]}]}}
```

All problems of a spec or patch come back together. Results do not echo the spec.

### Studio specs

One archetype page, several archetype pages of one app (`{app, pages: [...]}`), or a full typed plan (`version: 2`). The first two go through `studio_authoring/archetypes.py`, so the same input gives the same blocks while the site's metadata is unchanged. Builder specs belong to `builder_authoring/service.py`.

A list page opens a record page by naming its route: `opens: "/customers/:customer"` on `work_queue`, `browse_detail`, `entry` or a `data_table`, and a page with archetype `record` on that route. The record page reads the document from the address through a normal Studio list source, so permissions apply and an unreadable record looks like a missing one. `load_more` adds a button and a server-side total; search and chips filter on the server. Adding pages to an app also adds them to the navigation of earlier drafts that nobody edited (`navigation_updated` in the result; their revision changes).

## Security model

- **Identity.** Calls run as the key's user with that user's own Frappe permissions. The package adds no `ignore_permissions` and no `set_user`. Browser sessions are refused on this endpoint.
- **Scopes.** `mcp:read` plus the tool's scope. An OAuth token that is not limited to named scopes may read, but is refused for writing and publishing.
- **New Studio apps** need the System Manager role *and* Studio's own create permission. Adding pages needs write permission on the app, and the user must own it: an app of another user is refused, even one Huf built. DeskAI's own rule, Administrator only, is unchanged.
- **Drafts are saved directly.** Create and patch never touch what visitors see. On a published Studio page `set_filter` is refused, because Studio serves data sources live.
- **Publishing always needs a person.** The first call parks an `Agent Tool Confirmation` named `mcp_capability:@pages.publish`. It is bound to the page, revision, draft digest, route, guest access, client, credential and the exposed DocType, fields and filter. Record counts are not bound, so new records do not void it. The user has 15 minutes to decide and the agent 30 more to use it, once. Any edit voids it.
- **No tool decides an approval,** and a request that carries a key or token cannot decide one (`tool_confirmation/mcp_capability.py: guard_decision`). There is no tool to delete, unpublish, write scripts or create DocTypes.
- **All or nothing.** Every write runs in a savepoint that is rolled back on any exception (`pages/gate.py: atomic`). Frappe commits a POST that returns normally, and MCP refusals are normal responses.
- **Limits.** 64 KB of arguments, 60 calls a minute per user and per credential, 60 creates an hour per user, plus the key's own limit.
- **Audit.** `page_validate`, `page_create`, `page_patch`, `page_publish`, `approval_requested`, `deny` and `failed` go to the `huf.mcp_capabilities` log with the page, revision and digest, never the content.

Two risks remain with the site owner:

- The approver is the user who owns the key. An agent that also controls that person's signed-in browser could approve its own request. Use a dedicated user for the key, and do not leave that user signed in on a browser the agent can drive.
- These rules cover only what goes through Huf. If the same user also has Frappe's own MCP server enabled, an agent can publish there without them. Keep Frappe's MCP server off for the key's user.

## Publishing a Studio page

The approved draft is promoted in the call. When the bench can build bundles, the build runs in a background job, and `huf_page_check` reports `build: queued | built | failed`. The result says `verified: "stored"`: Huf confirmed the approved draft is what is stored, but did not open the live page, because an access key has no browser session. No restore point is kept, unlike a DeskAI publish.

## Huf tab in the Builder editor

Huf ships a Builder plugin named Huf that checks the open page. Builder installs an app's plugin turned off, so the tab is missing until someone with the System Manager or Website Manager role opens **Plugins** in Builder's settings and turns **Huf** on. Page tools and publishing work without it.

## Code map

| File in `huf/ai/external/pages/` | Role |
|---|---|
| `tools.py` | Tool schemas, handlers, argument checks, audit |
| `gate.py` | Site flag, scopes, savepoint, idempotency, creation quota |
| `errors.py` | One error shape from every engine and Frappe exception |
| `guide.py` | The guide: prose from the skill, lists from the live registries |
| `studio_spec.py`, `studio.py`, `studio_site.py`, `studio_publish.py` | Studio adapter over the DeskAI authoring engine |
| `builder.py` | Builder adapter over `deskai/builder_authoring/service.py` |
| `publish.py` | Approval request, card, approve-time recheck, publish |

The skill `huf_page_authoring` (`huf/ai/skills/builtin/`) holds the hand-written guide text. `pages/skill.py` appends the generated lists, so a client that supports skills reads what the tool says. To publish it over MCP, see [Skills publishing](../skills-publishing.md).

Tests: `python3 -m pytest huf/ai/external/pages` runs the shipped dispatcher, Studio compiler and approval code on an in-memory site (`tests/fake_site.py`). No bench is needed.
