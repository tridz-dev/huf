# Flow Architecture

This page routes contributors to the current Flow contracts and implementation. The Flow graph
schema and engine were reorganized after the earlier architecture draft, so the linked contracts
and current source are authoritative when any description differs.

## Contracts

- [`../flow/FIELD_CONTRACT.md`](../flow/FIELD_CONTRACT.md) defines the serialized graph accepted
  by save-time validation. The backend uses the shared graph IR in `huf/ai/graph/`; a saved Flow
  graph has node routing pointers and type-specific routing fields, not a top-level `edges` array.
- [`../flow/GUARANTEES.md`](../flow/GUARANTEES.md) describes the tested runtime guarantees and
  their limits.
- [`../flow/USER_GUIDE.md`](../flow/USER_GUIDE.md) documents the current user-facing builder and
  run behavior.
- [`../flow/BUILDER_EMBED.md`](../flow/BUILDER_EMBED.md) documents the app-scoped embedded builder
  and its available node palette.

## Backend

| Area | Implementation |
|---|---|
| Graph schema, validation, expressions, and deterministic operations | `huf/ai/graph/` |
| Flow run engine and execution lifecycle | `huf/ai/flow/engine.py`, `huf/ai/flow/engine_parts/`, `huf/ai/flow/nodes/` |
| Definition, run, approval, and trigger APIs | `huf/ai/flow/api.py`, `huf/ai/flow/app_scope/`, `huf/ai/flow/gateways/` |
| Built-in and app-registered step catalog | `huf/ai/flow/catalog/`; app extensions use the `huf_flow_nodes` hook |
| Trigger scheduling and dispatch | `huf/ai/flow/gateways/`, `huf/ai/flow/policy/` |

A `Flow Definition` stores the validated graph JSON. The React Flow canvas represents connections
as UI edges; `frontend/src/services/flowSerializer.ts` converts those connections to and from the
backend graph IR. Read the field contract before changing node configuration or routing fields.

### App-registered steps

Installed apps can register step types through `huf_flow_nodes`. The registry validates names and
hook declarations, resolves handlers only from installed-app hooks, and supplies a `NodeCallContext`
to handlers. Flow configuration does not choose an import path. A registered handler runs as
trusted server-side application code with the run user's permissions; review its authorization,
side effects, wait/resume behavior, and simulation mode as application code.

### APIs and access checks

`huf/ai/flow/api.py` exposes Flow operations used by the frontend and other callers. App-scoped
routes and access rules are organized under `huf/ai/flow/app_scope/`. Check the specific API guard
and current tests before changing who may view, edit, run, publish, or approve a Flow. The full
DocType fields are in [`../reference/doctypes.generated.md`](../reference/doctypes.generated.md).

## Frontend

The visual builder is under `frontend/src/components/flow/` and `frontend/src/components/FlowCanvas.tsx`.
`frontend/src/services/flowSerializer.ts` owns graph-IR conversion; `frontend/src/services/flowApi.ts`
provides the Frappe API boundary. Keep UI connection state separate from serialized graph config:
the serializer derives backend routing pointers from canvas connections.

## Tests

Backend Flow tests are under `huf/ai/flow/tests/` and graph validation tests under
`huf/ai/graph/tests/`. Frontend builder and serializer tests live beside their components and
services. For a behavior change, update the contract or guarantee documentation with the tests.
