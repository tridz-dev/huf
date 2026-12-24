# External capabilities over MCP

Huf can expose selected procedures, flows, agents and knowledge sources to external MCP
clients, such as a terminal or desktop coding assistant. The client discovers what has been
published to it and invokes it. Every call runs as the authenticated Huf user, under that
user's normal permissions.

This is the provider side described in ADR 0003. There is one MCP endpoint,
`POST /huf/api/v1/mcp`, served through the v1 API router. It shares the v1 sign-in methods,
per-key rate limit and user switching. It is the first Huf-as-provider MCP endpoint: before
this change Huf had no MCP server, so the endpoint is registered as a v1 route rather than
added to an existing server.

## Setup

1. Turn the feature on for the site. It is off by default:

   ```
   bench --site <site> set-config huf_mcp_published_capabilities 1
   ```

2. Publish a capability. In the desk, open **MCP Published Capability** and create a record.
   Only a System Manager (Huf Admin) can publish.
   - **Capability Key**: the lowercase name clients use, for example `orders.lookup`.
   - **Target Type** and **Target**: a Procedure (`Agent Procedure`, must be Active), a Flow
     (`Flow Definition`), an Agent, or a Knowledge source (`Knowledge Source`, retrieval only).
   - **Input Schema**: derived from the target when left empty. You can override it with any
     JSON Schema (draft 2020-12) whose top level is an object. The schema is a snapshot taken
     when you save: later edits to the procedure or flow contract are not picked up until you
     save the capability again. A `pattern` or `patternProperties` regex that repeats a
     repeated group (for example `(a+)+`) is refused on save, because it can make matching
     take exponential time. **Output Schema** is optional. When set, the result is cut down to
     the declared properties at every depth (an object keeps only its `properties` unless
     `additionalProperties` is `true` or a schema; arrays are filtered through `items`) and
     then checked against the schema. Without an output schema the target's result is
     returned as is, except that values nested deeper than 8 levels are replaced by
     `"[omitted: too deep]"`, strings over 16 KB are cut and lists keep their first 500 items.
   - **Visibility**: `Private` (only the publisher), `Role` (users with one of the Allowed
     Roles) or `Site` (any signed-in user). Visibility never grants access by itself. The
     caller must also be able to read the target.
   - **Clients**: the credentials allowed to call it. Use `Huf API Key` with the key's name,
     or `OAuth Client` with the OAuth client's name. A capability with no client rows is not
     callable by anyone. `External Agent Connection` is reserved and never matches yet.
   - **Requires Approval**: `Never`, `Always` or `Per Policy`. `Per Policy` is treated as
     `Always` until approval policies exist.
   - **Max Calls Per Hour**: a per-user limit for this capability. `0` means the default of 600.
   - **Enabled**: nothing is visible until this is ticked.

3. Give the client a credential.
   - API key: create a **Huf API Key** for the user, with the scopes `mcp:read` plus the run
     scope for each target type: `procedures:run`, `flows:run`, `agents:run` or
     `knowledge:read`. Send it as `X-Huf-Api-Key: <key>`.
   - OAuth: a Frappe OAuth bearer token, sent as `Authorization: Bearer <token>` (or
     `X-Huf-Authorization: Bearer <token>`). Tokens with the `all` scope are refused here
     (403 `insufficient_scope`). Each token is limited to the Huf scopes it lists:
     `mcp:read skills:read agents:read agents:run conversations:read knowledge:read
     procedures:run flows:run`. A bad bearer token never falls back to a browser session.
     The scope limit applies to this endpoint only; a token still works on other Frappe APIs
     with the user's own authority.

   Browser sessions are refused on this endpoint. An unauthenticated request gets a 401 whose
   `WWW-Authenticate` header points at the protected-resource metadata, so clients can start
   the sign-in on their own.

   Claude Code connects with one command, then signs in from `/mcp`:

   ```
   claude mcp add --transport http huf https://<site>/huf/api/v1/mcp
   ```

## Client configuration

The user behind the key or token needs desk access (the `Desk User` role) or a role listed under
System Settings > Additional MCP Roles, as for Frappe's own MCP server. Otherwise the answer is 403.
A key limited to selected agents also limits the agents that those agents start with the Run Agent
and delegate tools.

Any MCP client that speaks JSON-RPC over HTTP (streamable HTTP) can connect.
For example:

```json
{
  "mcpServers": {
    "huf": {
      "type": "http",
      "url": "https://<site>/huf/api/v1/mcp",
      "headers": { "X-Huf-Api-Key": "<key>" }
    }
  }
}
```

Supported methods: `initialize`, `ping`, `tools/list`, `tools/call`. Notifications get an
empty `202` response. Batches are refused.

Replies are JSON. The agent tools `huf_agent_run` and `huf_run_get` (site flag
`huf_mcp_agent_tools`) answer as an SSE stream when the request has `Accept: text/event-stream`:
`notifications/progress` events with the run status, if the request carries
`params._meta.progressToken`, then the JSON-RPC response as the last event. In a stream
`huf_agent_run` waits up to 10 seconds for the run to end, if the credential has
`conversations:read`; `huf_run_get` waits for its `wait_seconds`. Both share the limit of one
waiting call per credential.

## Tools

This group has two tools. A second group, `huf_page_*`, builds Studio and Builder pages. It has its
own site flag and scopes and works without this one: see [Page authoring](architecture/page-authoring.md).

`huf_discover` takes optional `query` and `limit` arguments. It returns the capabilities this
user and this client may invoke right now, each with `name`, `title`, `description`, `kind`,
`inputSchema`, `outputSchema` (when set), `requires_approval` and `schema_version`.

`huf_invoke` takes `capability` (required), `arguments` (an object), and optionally
`approval_id` and `idempotency_key`. It returns:

- `status: "completed"` with `result`, the target's result shaped by the output schema. Agents
  are queued, so for an agent you get the `run_id` and `status: "queued"`. Flows and procedures
  run to completion and return their run id and status. When a procedure or agent run fails,
  `result.error` is a stable `{"code": "procedure_failed" | "agent_failed", "message"}`; the
  exception text stays in the server log (`huf.mcp_capabilities`) and on the run.
- `status: "approval_required"` with `approval_id` and `expires_at`, when the capability needs
  approval.
- a tool error, `isError: true` with `{"error": {"code", "message"}}`, when the call is refused.

## Approvals

When a capability requires approval, the first `huf_invoke` runs nothing. It parks the
request as an **Agent Tool Confirmation** bound to an HMAC of the exact capability, schema
version, target (type and name), calling client and credential, and arguments, and returns
the `approval_id`.

- The approval card shows what will run: the capability title, its target and the arguments
  as `key: value` lines. Values under secret-looking keys (password, token, API key, OTP and
  similar) show as `[redacted]`; each value is cut at 200 characters, nesting stops at 4
  levels and the card at 40 lines or 2,000 characters (`arguments_truncated` is then true).
  The card is visible only to the requesting user (pending approvals, `GET
  /huf/api/v1/approvals` under `summary.arguments`) and to System Manager. The requesting
  user also gets a realtime `huf:approval-requested` event in their own room.
- The requesting user approves or denies it in Huf. It appears with the other pending
  approvals, through `huf.ai.tool_confirmation.decide` or `POST /huf/api/v1/approvals/{id}/decision`
  from a signed-in browser session. A request that carries an API key or token is refused, so
  the credential the MCP client holds can never approve its own request. The MCP server has no
  approval tool.
- Only the requesting user can decide it. At approval time Huf checks again that the
  capability is still enabled, its stored schemas still match its schema version, it still
  points at the same target, and the user can still read the target. Repointing a capability
  invalidates its pending approvals.
- After approval, the same credential calls `huf_invoke` again with the same arguments and
  the `approval_id`. Different arguments, or another key or token of the same user, are
  rejected with `approval_args_mismatch`.
- An approval is single use (`approval_not_usable` on reuse). A pending request expires after
  15 minutes. An approved request must be used within 30 minutes of the decision
  (`approval_expired`). The scheduled sweeper closes stale rows.
- An idempotency key reused while a request is pending returns the same `approval_id`, so
  retries do not create duplicate approval cards.

## Security model

Every call repeats these checks, in this order, and fails closed:

1. The feature flag is on, and the credential is an API key or OAuth token with `mcp:read`.
2. The capability exists and is enabled, and its stored schema version still matches its
   stored schemas (tampering fails closed). This compares against the schemas stored at
   publish time only; it does not detect later changes to the target's own contract.
3. The calling client (API key name, or the OAuth client behind the token) is listed on the
   capability.
4. The caller passes the visibility rule (Private, Role or Site).
5. The caller can read the target document under normal Frappe permissions.
6. The credential has the run scope for the target type. For agents, the key's agent
   restriction also applies.
7. Server-owned arguments are removed before validation, hashing or execution: `user`,
   `as_user`, `run_as`, `impersonate`, `session_user`, `owner`, `modified_by`,
   `ignore_permissions`, `agent_run_id`, `run_id`, `flow_run_id`, `procedure_run_id`,
   `agent_name`, `agent_id`, and any key starting with `_`. The response lists what was
   removed in `stripped_arguments`.
8. The arguments are validated against the published input schema, after a nesting check
   (more than 32 levels is refused).
9. Rate limits and the approval gate apply, then the target runs through its existing runner
   as the calling user. Documents are inserted with normal permission checks, and permission
   is never bypassed.

Unknown, disabled, hidden and unauthorized capabilities all return the same `not_found`
error, so a client cannot probe for capabilities it may not use. A schema validation error
may quote the offending value back to the same caller (for example `'abc' does not match
'^x$'`); it is never shown to anyone else or written to the audit log. Unexpected failures
return `execution_failed` and are logged without arguments. A request body nested too deeply
to parse returns a JSON-RPC parse error (`-32700`).

## Audit

Each discover, invoke, denial, approval request, approval rejection, execution, failure and
idempotent replay writes one JSON line to the `huf.mcp_capabilities` logger
(`logs/huf.mcp_capabilities.log`). A line holds the user, auth mode, client, capability,
outcome code and an HMAC of the arguments. It never holds the arguments, outputs, keys or
tokens. The approval itself is also kept on its Agent Tool Confirmation row: requester,
decider, times, arguments hash and outcome. The stored arguments are cleared once the
request is executed, denied or expired.

## Limits

| Limit | Value |
|---|---|
| Request body | 256 KB |
| Arguments | 64 KB |
| Result | 64 KB (larger results return `{"truncated": true, "preview": ...}`) |
| Calls per user | 60 `tools/call` per minute (discover and invoke, refused calls included, counted before anything is loaded) |
| Calls per credential | 60 `tools/call` per minute per API key or OAuth token |
| Calls per user per capability | `Max Calls Per Hour`, default 600 |
| API-key requests | the key's `rate_limit_per_minute` (v1 router) |
| OAuth requests | per token, `huf_api_v1_oauth_rate_limit_per_minute` site config, default 120 (v1 router) |
| Active agent runs | `huf_mcp_max_active_agent_runs_per_user` site config, default 3 queued or running agent runs started through the gateway per user (`too_many_active_runs`) |
| Discover work | only capabilities listing the calling client, at most 200 loaded and permission-checked per call |
| Idempotency keys | 128 characters, kept 24 hours, scoped to user, credential and capability |
| Discover results | 100 |

## Not covered yet

- Per-capability MCP tools (`tools/list` lists only `huf_discover` and `huf_invoke`).
- A queryable audit table and a UI for authorized clients and audit (planned separately).
- Approval policies (`Per Policy` behaves like `Always`).
- Streaming results and polling a long run (use the v1 runs API with the returned `run_id`).

## Managing capabilities in the Huf app

Open **MCP servers** and switch to the **Published to clients** tab. A System Manager (Huf Admin)
can publish a capability from an existing procedure, flow, agent or knowledge source, switch it on
or off, delete it, and choose which API keys or OAuth clients may call it. A banner appears while
the site setting `huf_mcp_published_capabilities` is off.

The **Approvals** tab lists the requests an MCP client made for capabilities that need approval,
with the arguments the client sent. They are only ever decided by the person who made the request,
never automatically. The **Recent requests** tab shows the same requests with their outcome.
Calls that needed no approval are written to the `huf.mcp_capabilities` log only, so a complete
audit trail still needs a dedicated audit table.
