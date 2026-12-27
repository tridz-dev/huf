# Context index

Compact router into `docs/architecture/` and `docs/reference/`. This file stays an index — when
to read each document and what it covers — not a summary of their content. If you're reading
this from the root [`AGENTS.md`](../../AGENTS.md), you've already been pointed at the right row
below; if you're browsing directly, match your task's area to the "Read first" column.

## Architecture (behavior, control flow, the "why")

| Area | Read first | Canonical implementation |
|---|---|---|
| Agents, conversations, runs, streaming, prompt caching | [`architecture/agent-runtime.md`](../architecture/agent-runtime.md) | `huf/ai/agent/`, `huf/ai/conversation/`, `huf/ai/orchestration/` |
| Core tools (OCR/image/audio) + tool discovery/sync + file-attachment OCR/STT | [`architecture/tools-and-integrations.md`](../architecture/tools-and-integrations.md) | `huf/ai/sdk_tools.py`, `huf/ai/handlers/`, `huf/ai/tools/registry.py`; tool catalog in `reference/tools.generated.md` |
| Knowledge / RAG | [`architecture/knowledge.md`](../architecture/knowledge.md) | `huf/ai/knowledge/` (indexer, retriever, pluggable backends) |
| Conversation Data + Memory Record (two distinct systems) | [`architecture/memory.md`](../architecture/memory.md) | `huf/ai/memory/`, `huf/ai/memory_tools.py`, `huf/ai/conversation_data_tools.py` |
| Page authoring by an external coding agent (MCP server, `huf_page_*`) | [`architecture/page-authoring.md`](../architecture/page-authoring.md) | `huf/ai/external/pages/`, `huf/ai/external/dispatch.py` |
| MCP client integration | [`architecture/mcp.md`](../architecture/mcp.md) | `huf/ai/mcp_client.py`, `huf/ai/mcp_oauth.py` |
| Flow Engine, app-registered Flow steps, and Flow Builder | [`architecture/flows.md`](../architecture/flows.md); current graph contract in [`../flow/FIELD_CONTRACT.md`](../flow/FIELD_CONTRACT.md), app-scoped builder in [`../flow/BUILDER_EMBED.md`](../flow/BUILDER_EMBED.md), guarantees in [`../flow/GUARANTEES.md`](../flow/GUARANTEES.md), user guide in [`../flow/USER_GUIDE.md`](../flow/USER_GUIDE.md), and text/state/doc operations in [`architecture/flow-text-state-create-doc.md`](../architecture/flow-text-state-create-doc.md) | `huf/ai/flow/`, `huf/ai/flow/catalog/node_registry.py`, `huf/ai/graph/`, `frontend/src/components/FlowCanvas.tsx` |
| Decision Runtime (bounded provider-neutral decisions) | [`architecture/decision-runtime.md`](../architecture/decision-runtime.md) | `huf/ai/decision/` |
| RBAC (dashboard/API permissions) + Execution Profile (sandboxed tool-call approval) | [`architecture/execution.md`](../architecture/execution.md) | `huf/permissions.py`, `huf/ai/tools/execution/`, `huf/ai/tools/ssh_execution.py` |
| App seeding (resource discovery from installed apps) | [`architecture/apps.md`](../architecture/apps.md) | `huf/ai/app_seeding/` |
| Dynamic custom data tables (`Huf Data Table`) | [`architecture/data-tables.md`](../architecture/data-tables.md) | `huf/huf/doctype/huf_data_table/`, `huf/ai/tools/builder.py` |
| SSRF protection + API key/credential storage | [`architecture/security.md`](../architecture/security.md) | `huf/ai/outbound/ssrf.py`, `huf/ai/http_handler.py`, `huf/ai/providers/litellm.py` |
| Frontend structure, commands, visual design pointer | [`architecture/frontend.md`](../architecture/frontend.md) | `frontend/src/`; visual rules in [`../../DESIGN.md`](../../DESIGN.md) |
| Gateways (inbound channels, provider adapters, and runbooks) | [`../gateways/`](../gateways/) and [`../features/whatsapp.md`](../features/whatsapp.md); no single architecture overview yet | `huf/ai/gateway_service.py`, `huf/ai/gateway_*`, `huf/ai/flow/gateways/` |
| Plug-in points core reads without naming a feature (`huf_template_lookup`, `huf_api_v1_routes`) | [`architecture/plugin-points.md`](../architecture/plugin-points.md) | `huf/ai/channels/templates/lookup.py`, `huf/api/v1/extensions/` |
| API idempotency (`Idempotency-Key` on `/api/method` and v1) | [`architecture/api-idempotency.md`](../architecture/api-idempotency.md) | `huf/api/idempotency.py`, `huf/ai/whatsapp/send_keys.py` |

## Reference (exact inventories — generated, not hand-maintained)

| What | File | Regenerate with |
|---|---|---|
| DocTypes: fields, types, links | [`reference/doctypes.generated.md`](../reference/doctypes.generated.md) | `python3 docs/reference/generate_doctypes.py` |
| Integration tools: params, function paths | [`reference/tools.generated.md`](../reference/tools.generated.md) | See `AGENTS.md` for the v16 bench regeneration command |

**Never hand-edit a `.generated.md` file or copy its content into `AGENTS.md` / an architecture
doc.** If a field or tool looks wrong, fix the source (schema or registry) and regenerate.

## Other durable material

| What | Where |
|---|---|
| Design decisions and rationale | `docs/adr/` |
| Temporary plans, proposals, status/TODO tracking | `docs/plans/` (e.g. [`known-issues.md`](../plans/known-issues.md)) |
| Point-in-time material kept for provenance only | `docs/archive/` (create as needed; never cite as current behavior) |

## When a doc and the code disagree

Code, DocType JSON schemas, and tests are authoritative. These docs were first written in
2026-08 and have not all been revalidated against the current branch; source links and line
numbers may have moved. If you find a mismatch: trust the code, fix the doc in the same change,
and don't propagate the stale claim into a new file.
