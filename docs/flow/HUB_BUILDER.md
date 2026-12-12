# Hub flow builder: building and shipping a whole solution

The Hub Orchestrator builds flows, agents and apps from chat. This page covers the whole-solution layer
(T06-PR9): the solution manifest, `test_solution`, the deploy plan and the playbook in the Hub's instructions.

Everything here is behind the same gate as the other flow-builder tools: the site kill switch
`huf_hub_flow_builder_enabled` (default on) and the System Manager / Huf Manager roles.

## The playbook (what the Hub is told to do)

1. **Discover**: `list_flows`, `get_flow`, `list_flow_node_types`, `describe_flow_node_type`, `list_flow_step_tools`, `describe_doctype_for_flow`.
2. **Fork or draft**: `fork_flow_to_draft` for a live flow, `create_flow_draft` for a new one. Active flows are never edited in place.
3. **Patch**: `update_flow_draft`.
4. **Validate**: `validate_flow_draft` (publish mode).
5. **Dry-run**: `generate_flow_test_payload`, `dry_run_flow` (test mode: sends and changes are simulated), `diagnose_flow_run` on failure.
6. **Whole solution**: `get_solution_plan`, `test_solution`, `deploy_solution_plan`.
7. **Diff and approval**: `preview_flow_publish`, then `publish_flow_draft`, which is parked until the user approves.

The Hub must never claim success without a tool result saying so.

## Solution manifest: `get_solution_plan(conversation_id, flow_ids?, confirm?)`

The manifest is recorded on the existing **Solution** DocType; there is no second store.

| Part | Where it comes from |
| --- | --- |
| flows | `Flow Definition.solution` = the conversation's solution |
| agents, apps | the conversation's bounded `_recent_resources` (agents and apps the Hub created) plus the solution's primary agent and each app's agent |
| tools, tables | derived from each agent's attached tools (`HF ...` reference DocTypes are tables) |

The conversation only stores a pointer to its Solution (`conversation_data._hub_solution`).

- Without `flow_ids` the call only reads.
- With `flow_ids` it previews adding those flows. With `confirm=true` it creates the Solution (if the conversation has none) and links the flows.
- The Solution created is `Paused` with `test_mode` on: it groups what was built and routes no gateway traffic.
- A flow is refused when it belongs to an app, belongs to a different solution, or the caller cannot write it.
- Creating a Solution needs create permission on `Solution` (System Manager by default).
- The manifest is bounded to 50 members per kind (`truncated` says when it was cut).
- A conversation the caller cannot read is reported as "not found".

## `test_solution(conversation_id)`

No side effects. For each member:

- **flow**: publish-mode validation; if valid, one dry run in test mode (at most 10 dry runs per call). A run paused for an approval counts as passed and is reported, never approved.
- **agent**: static smoke only (provider, model and instructions set; every attached tool exists). Agents are not run; use `delegate_to_agent` for a live check if the user wants one.
- **app**: capabilities JSON parses and passes `validate_app_capabilities` against the app's agent.

The result has `ok`, `checks[]` and `failed`. An empty solution is not `ok`.

## `deploy_solution_plan(conversation_id)`

Read-only. Returns ordered steps (agents, then flows, then apps), each naming its tool, arguments and gate:

| Step | Tool | Gate |
| --- | --- | --- |
| publish a draft agent | `publish_agent` | `confirm` (preview first) |
| publish a draft flow | `publish_flow_draft` with the fingerprint | parked for the user's approval; stale after any edit |
| enable an app | `install_app` | `confirm` (preview first) |

There is no "deploy everything" call and nothing in this module publishes. Flows that fail validation are listed with `ready: false`.

## Instruction rollout

The playbook sits in the seed file `huf/huf/agents/hub-orchestrator.json` between `[FLOW BUILDER PLAYBOOK v1]` and
`[/FLOW BUILDER PLAYBOOK v1]`. On migrate, `ensure_hub_orchestrator_instructions`:

- replaces instructions that lack the older `HUB DELEGATE v1` marker (unchanged legacy behaviour);
- otherwise leaves the admin's text alone and only appends the playbook block, or replaces an older-version block in place;
- does nothing when the site already has this version or newer.

To change the playbook, edit the block in the seed and bump `vN` in both markers.

## Triggers: what starts a flow

A trigger is a step whose type starts with `trigger.`; there is no trigger field on Flow Definition. A new draft starts with
`trigger.unset`, a placeholder that cannot run. `list_flow_node_types` lists the real kinds (category `trigger`,
`is_trigger: true`) with their config schema, an example config and output ports (`next`, `error`):

| kind | type | config |
| --- | --- | --- |
| schedule | `trigger.schedule` | `cron` (5 parts), optional `time_zone` |
| webhook | `trigger.webhook` | `method` GET or POST; the secret is set by an administrator in the canvas |
| doc-event | `trigger.doc-event` | `doctype`, `event` |
| app | `trigger.app` | `app` |
| gateway, whatsapp, telegram | `trigger.gateway` and the like | `gateway` |

There is no separate manual trigger: any flow with a trigger can be run by hand (Run / Test, `dry_run_flow`).

`list_flow_node_types` takes `category` (exact; an unknown one is an error listing the valid ones) and `query` (free text,
case-insensitive, matched against type, label, description and category). `create_flow_draft(trigger={kind, config})`
replaces the unset trigger and wires it to the first step added by `ops` unless `ops` connect it. `update_flow_draft` accepts
the same through the op `set_trigger {kind, config?}`. A bad cron or time zone is refused with a plain sentence.
