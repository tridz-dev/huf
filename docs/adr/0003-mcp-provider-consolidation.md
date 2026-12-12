# ADR 0003: Consolidate Huf-as-MCP-provider onto the external gateway

Status: Proposed
Date: 2026-12-01
Supersedes: PR #741 ("MCP Server: Huf as a Tool Provider", docs-only design)
Depends on: PR #869 ("External intelligence: authenticated MCP gateway and durable session bridge")

## Context

Two open designs describe Huf exposing its capabilities to external MCP
clients (Claude Desktop, Cursor, Codex, custom CLIs):

- **#741** is a docs-only proposal for an MCP server that publishes Huf tools.
  It has no implementation.
- **#869** implements an authenticated external gateway under
  `huf/ai/external/` (JSON-RPC over HTTP in `core/jsonrpc.py`, capability
  classes in `core/capabilities.py`, policy in `core/policy.py`, identity in
  `core/identity.py`, approvals in `approvals.py`, OAuth in `oauth.py`) and
  documents it in `docs/external-intelligence.md`.

Two designs for the same surface would fork auth, approval and schema logic.
#869's policy model classifies actions as read / write / communicate, but it
has no way to say "publish this procedure, with this input schema, as an MCP
tool". This ADR settles that.

Checked against the code on the integration branch (2026-12-01):

- #869 is **not merged**. `huf/ai/external/` and `docs/external-intelligence.md`
  are absent on this base. The plan referred to `huf/ai/external/capabilities.py`
  and `core/policy.py`; in #869 the real paths are
  `huf/ai/external/core/capabilities.py` and `huf/ai/external/core/policy.py`.
- `Agent Procedure` has `input_schema` / `output_schema` fields. `Flow Definition`
  has **no** input-schema field; flow inputs are only implied inside
  `definition_json`.
- `huf/ai/tools/gateway_pairing_tools.py` is **not** dead code: it is referenced
  from `huf/ai/tools/channel_specs/__init__.py` (setup_gateway,
  test_gateway_health, list_pairing_requests, approve_pairing_code). It is out
  of scope here and must not be removed as part of MCP work.
- `X-Huf-Api-Key` is already the v1 API credential (`huf/api/v1/auth.py`), with
  scopes in `huf/huf/doctype/huf_api_key/huf_api_key.py::ALLOWED_SCOPES` and
  `huf/api/v1/scopes.py`.

## Decision

1. **One MCP server: the #869 external gateway.** Huf-as-MCP-provider is built
   on `huf/ai/external/`. No second MCP endpoint is added. #741 is closed with
   a link to this ADR; its useful content (tool naming, client setup snippets)
   moves into `docs/external-intelligence.md` as a follow-up after #869 merges.

2. **Published capability model.** A capability is exposed to MCP clients only
   when an admin explicitly publishes it. A published capability records:
   source doc (type + name), MCP tool name, description, input JSON Schema,
   policy class (read / write / communicate, reusing #869's classes), whether
   approval is required, and allowed roles/scopes. Unpublished means invisible
   in `tools/list` and rejected on `tools/call`.

3. **Tiers.** Publishable, in order of rollout:
   1. Agent Procedures (`Agent Procedure`),
   2. Flows (`Flow Definition`),
   3. Agents (run an agent with a message).
   Raw DocType CRUD (`get_doc`, `set_value`, list/insert/delete) is **not**
   publishable and stays off. Existing internal tools are not auto-exported.

4. **Identity.** Every call runs as an authenticated Frappe user, and normal
   Frappe permissions apply on top of publication. There is no anonymous or
   service-only identity; a CLI key resolves to the key's owner user.

5. **Schema source.**
   - Procedures: `Agent Procedure.input_schema`, normalised to JSON Schema
     (draft 2020-12 subset accepted by MCP `inputSchema`).
   - Flows: derived from the flow's start/input node in `definition_json`.
     Because there is no explicit field today, a flow without a derivable input
     shape publishes as `{"type": "object"}` with free-form input until an
     explicit flow input schema is added (open question 2).
   - Agents: fixed schema `{message: string, conversation_id?: string}`.

6. **Approvals.** Write and communicate calls that need approval reuse #869's
   External Action Approval record and flow. They converge with the shared
   approval primitive proposed in #512 when that lands; no MCP-specific
   approval store is added. Mapping: read -> no approval by default; write ->
   approval when the capability says so; communicate -> approval required by
   default.

7. **Transport.** #869's JSON-RPC over HTTP (MCP Streamable HTTP). No stdio
   server in Huf; local stdio clients use a thin proxy that forwards over HTTP.

## Auth matrix

| Client type | Credential | Resolves to | Scope check |
|---|---|---|---|
| Interactive MCP client (Claude Desktop, Cursor) | Frappe OAuth (#869 `oauth.py`) | OAuth user | publication + Frappe perms |
| Server/automation | Frappe API token (`token key:secret`) | token user | publication + Frappe perms |
| CLI-driven MCP server / proxy | `X-Huf-Api-Key` (decided here) | key owner | key scopes (`mcp:read` to list; run scopes such as `procedures:run`, `flows:run` to call; none of these exist yet in `ALLOWED_SCOPES`, see open question 3) + publication + Frappe perms |
| Session cookie | not accepted on the MCP endpoint | - | - |

A call must pass all three gates: credential valid, capability published and
allowed for the caller, Frappe permission on the underlying doc.

## Consequences

- Single code path for auth, policy and approvals; #741 needs no implementation.
- T07-PR10, PR11 and PR12 (MCP publication, schema export, client docs) are
  **blocked until #869 merges**. If #869 stalls, revisit this ADR rather than
  reviving #741.
- `docs/external-intelligence.md` is edited only after #869 merges (it does not
  exist on the current base).
- Backwards compatibility: none affected; this is a documentation decision.

## Open questions

1. Where publication is stored: fields on `Agent Procedure` / `Flow Definition`
   versus a separate "Published Capability" DocType (leaning separate, so one
   record can carry policy, roles and tool name for any source type).
2. Add an explicit input-schema field to `Flow Definition`, or keep deriving it
   from `definition_json`?
3. Exact `X-Huf-Api-Key` scope names for MCP calls beyond `mcp:read` (reuse
   `procedures:run` / `flows:run`, or add `mcp:call`).
4. Whether #512's shared approval primitive replaces External Action Approval
   or wraps it.
5. Rate limits for MCP calls: reuse the v1 per-key limit (T07-PR1) or a separate
   gateway limit.
6. Tool-name collisions and versioning when a published procedure changes its
   input schema.
