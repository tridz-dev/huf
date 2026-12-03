# Seed Flow Definitions from External Apps

**Status:** proposal for app-seeded Flow Definitions only. App-registered Flow
steps and schema-driven configuration are already implemented through the
`huf_flow_nodes` hook. This document does not propose a second custom-node
system.

## 1. Current state

### App-registered Flow steps are implemented

An installed app can declare step types in `hooks.py` using `huf_flow_nodes`.
The current contract is implemented in
`huf/ai/flow/catalog/node_registry.py`. Types are namespaced by the declaring
app (for example, `crm.find_lead`), and declarations can provide a
`config_schema`, handler, routing mode, outputs, wait support, test simulation,
and publish-time validation. The builder reads the registered types and
renders their configuration from the schema; see
[`BUILDER_EMBED.md`](BUILDER_EMBED.md) and the beta 11 release notes.

Do not use the original proposal's `ext.node` wrapper or its hypothetical
`input_schema`/`outcomes` registry shape. A Flow Definition stores the
app-namespaced type directly and uses that type's current `config_schema`
contract.

### External apps cannot seed Flow Definitions

The app seeder scans each installed app's `huf/` directory. Its current
`LOAD_ORDER` includes event aliases, prompts, tools, knowledge, agents,
triggers, and app manifests, but not `flows/`. Although the scanner can list
files from a named folder, no Flow Definition loader validates or upserts
them. The current seeding guide explicitly defers Flow Definition loaders:
[`app_seeding_external_agents.md`](../app_seeding_external_agents.md).

Flow Definitions are also system-guarded records. They have an `owner_app`
field and an `is_system` flag, but the latter locks system records from
ordinary edits and deletion. They do not currently use the seeder's
`source_app`/`source_file` provenance fields. A Flow seeding design must settle
ownership and provenance semantics rather than treating `is_system` as a
generic marker for app-owned content.

## 2. Scope

The remaining feature is a safe, reviewable way for an external app to ship
Flow Definitions that use built-in nodes and that app's registered
`huf_flow_nodes` types.

This proposal does not change the node registry, Flow IR, builder forms,
runtime dispatch, or node permissions. It does not allow app files to name
arbitrary Python functions. It does not make installed flows active
automatically.

## 3. Proposed seed format and lifecycle

An app could place JSON definitions under `my_app/huf/flows/`, alongside its
other Huf seed files. The payload should use the current Flow Definition
fields (`flow_id`, `flow_name`, `description`, `category`, and
`definition_json`) and the current graph IR. A step provided by an app uses
its registered type directly, for example `crm.find_lead`.

The loader should:

1. Run after the seed types that a flow may reference, while preserving the
   existing deterministic seeding order.
2. Validate each definition with the same Flow validator used by normal Flow
   saves. Check that every node type is installed and registered, and report
   unavailable app/node or linked-agent references as actionable skipped
   records rather than creating a broken flow.
3. Insert new definitions as **Draft**. Publishing and activating triggers
   remain an explicit action by a user with the required capability.
4. Record which app and seed file supplied the definition. Decide whether
   `owner_app` can represent this relationship or whether separate provenance
   fields are needed; do not overload `is_system` without accounting for its
   existing visibility, edit, rename, and delete guards.
5. Make reseeding safe for local edits. The existing generic `_upsert_doc`
   updates a matching document from seed data, while the newer Agent/tool
   snapshot mechanism preserves fields changed by an admin. Flow definitions
   need an explicit policy that protects local edits to the graph, status,
   and settings and still allows a provider app to ship a deliberate update.
6. Define what happens when a provider app is upgraded, removed, or no longer
   registers a node used by one of its seeded flows. Never delete local
   changes implicitly. Report stale or unavailable definitions so an admin
   can decide whether to update, unpublish, or remove them.

The exact ownership model, update detection, removal behavior, and whether an
app may offer a separate update action remain design decisions. The current
seeder's policies for other document types are not uniform, so Flow behavior
must be specified and tested rather than inferred from the generic loader.

## 4. Example

This example assumes `crm` has installed and registered `crm.find_lead` with
the current `huf_flow_nodes` contract. It illustrates only the proposed seed
file; it is not a built-in example or an implemented CRM integration.

```json
{
  "flow_id": "crm_new_lead_followup",
  "flow_name": "New Lead Follow-up",
  "status": "Draft",
  "definition_json": {
    "nodes": [
      {
        "id": "find_lead",
        "type": "crm.find_lead",
        "config": {"email": {"$from": "trigger.email"}},
        "next": "qualify"
      },
      {
        "id": "qualify",
        "type": "agent.run",
        "config": {"agent": "Lead qualifier", "prompt": "Qualify this lead."}
      }
    ]
  }
}
```

The payload must be adjusted to the current Flow Definition schema and graph
IR before implementation. It must not be published or start a trigger during
app installation.

## 5. Acceptance criteria for implementation

- An installed app can seed a valid Flow using a registered app node; the
  resulting Flow Definition is Draft.
- Invalid graph data, unknown node types, or missing linked records are
  reported in the seed result and do not leave partial records.
- Reseeding an unchanged seed is idempotent.
- A local edit to a seeded graph or its operational settings is preserved;
  the provider's update is surfaced for review instead of silently replacing
  it.
- Removing an app or node does not silently delete or activate a Flow; the
  affected definition is clearly reported and handled through an explicit
  policy.
- Flow Definition ownership guards and normal publish permissions remain in
  force. Seeding does not create an alternate publish or execution path.

## 6. Open decisions

1. Should provider ownership use `owner_app`, separate seed provenance, or
   both, and which users may edit or delete provider-owned Drafts?
2. How should a reseed distinguish an untouched seed from an admin-edited
   Flow: field-level snapshot, definition hash, versioned source, or an
   explicit proposed-update record?
3. Should app removal leave a Draft with a missing-node warning, unpublish an
   Active Flow, or require an administrator to choose? It must not silently
   delete the record.
4. Which linked references are validated at seed time beyond node types,
   especially agent and tool references nested in the graph definition?
5. Should `flows/` load after triggers, agents, and app manifests, or should
   dependency declarations replace a fixed load order?

## References

- `huf/ai/flow/catalog/node_registry.py` — current app-node hook and registry
- `docs/flow/BUILDER_EMBED.md` — current builder behavior for app-registered
  nodes
- `huf/ai/app_seeding/seeder.py` — current seed folder order
- `huf/ai/app_seeding/loaders.py` — current generic upsert and seed snapshots
- `huf/huf/doctype/flow_definition/flow_definition.py` — Flow Definition
  ownership and system-record guards
- `docs/app_seeding_external_agents.md` — external-app seeding behavior and
  deferred Flow loader
