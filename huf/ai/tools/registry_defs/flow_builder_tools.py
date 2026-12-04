"""Flow Builder / solution tool definitions (re-exported by ``huf.ai.tools._registry``)."""

from huf.ai.tools.registry_defs.params import p as _p

# One wording for the confirm argument of every flow-draft write tool.
CONFIRM_RULE = (
	"Nothing is saved unless confirm=true. Without it (the default) the call only previews: it returns no saved "
	"flow and, for create_flow_draft, no flow_id."
)
CONFIRM_PARAM = (
	"true = save; false or omitted (default) = preview only, nothing is saved and no flow_id is returned. "
	"Pass confirm=true to actually save."
)

# Said once for every tool that saves a draft.
AFTER_SAVE_RULE = (
	"After a saved draft (confirm=true) ALWAYS call preview_flow_publish for that flow next and show the user "
	"its validation and changes; the result's next_step says so. Relay user_message to the user when present."
)

# ---------------------------------------------------------------------------
# Flow Builder read tools (T06-PR1): discovery only, no writes. Builder roles
# only, gated by the huf_hub_flow_builder_enabled kill-switch.
# ---------------------------------------------------------------------------

FLOW_BUILDER_READ_TOOLS = [
	{
		"tool_name": "list_flows",
		"description": (
			"List flows (automations) the caller can read, newest first, up to 'limit' rows. "
			"Filter by status (Draft, Active, Archived) and a text query. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.list_flows",
		"category": "Flow Builder",
		"parameters": [
			_p("status", description="Draft, Active or Archived"),
			_p("query", description="Text to match against flow id, name or description"),
			_p("limit", type="integer", description="Max rows, 1-50 (default 50)"),
		],
	},
	{
		"tool_name": "get_flow",
		"description": (
			"Get one flow's structure: nodes (id, type, label), edges, entry node and how many "
			"items are still unfinished. Secrets and sample payloads are never returned. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.get_flow",
		"category": "Flow Builder",
		"parameters": [_p("flow_id", required=True, description="Flow id, from list_flows")],
	},
	{
		"tool_name": "list_flow_node_types",
		"description": (
			"List the step types a flow can contain (built-in and app-supplied), with category, "
			"required config fields and routing. TRIGGERS (what starts a flow: schedule/cron, webhook, document event, "
			"app, chat gateway) are step types named 'trigger.<kind>' with category 'trigger' and is_trigger=true; "
			"each shows its config schema, an example config and output ports. There is no separate manual trigger "
			"(any flow can be run by hand once it has a trigger). Filter by exact category, and/or search with free "
			"text 'query' (matches type, label, description, category; e.g. 'schedule', 'cron', 'notification'). "
			"This is the ONLY source of valid step types: never invent one (there is no 'log' or 'data.log' step; "
			"use state.set, transform or output instead). If the user asks for something with no step, say so, query this "
			"catalogue for log/record/store/debug/notify, and name the closest real steps. Never leave a required field "
			"empty (required_config lists them; example_config shows a valid one). Data references are {\"$from\": \"input\"} "
			"or {\"$from\": \"input.<field>\"}, never {{trigger.body}} or {{$json}}. Fields with fixed choices list them in config_options "
			"(for example send.message category: marketing or service). Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.list_flow_node_types",
		"category": "Flow Builder",
		"parameters": [
			_p("category", description="Only step types in this category (e.g. trigger, ai, control, data); unknown values list the valid ones"),
			_p("query", description="Free text, case-insensitive: matches type, label, description and category"),
		],
	},
	{
		"tool_name": "describe_flow_node_type",
		"description": (
			"Describe one flow step type in full: each config field with type, requirement, description and, for "
			"fields with fixed choices, the allowed 'options'. The type must come from list_flow_node_types. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.describe_flow_node_type",
		"category": "Flow Builder",
		"parameters": [_p("type", required=True, description="Step type id, from list_flow_node_types")],
	},
	{
		"tool_name": "list_gateways",
		"description": (
			"List the gateways (chat and messaging channels) the caller may read: gateway name, type (provider) and "
			"status. Use a gateway name in a send.message step's 'gateway' and in gateway triggers; do not ask the "
			"user for it. Gateways the caller cannot read are not listed. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.list_gateways",
		"category": "Flow Builder",
		"parameters": [
			_p("query", description="Text to match against gateway name or type"),
			_p("limit", type="integer", description="Max rows, 1-50 (default 50)"),
		],
	},
	{
		"tool_name": "list_flow_step_tools",
		"description": (
			"List tools a flow tool-call step can use, with effect class (reads, changes or sends) and "
			"whether running them needs confirmation. Optionally search by text. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.list_flow_step_tools",
		"category": "Flow Builder",
		"parameters": [
			_p("query", description="Text to match against tool name, label or description"),
			_p("limit", type="integer", description="Max rows, 1-50 (default 50)"),
		],
	},
	{
		"tool_name": "describe_doctype_for_flow",
		"description": "List the fields a flow can read from a DocType, only if the caller may read that DocType. Read-only.",
		"function_path": "huf.ai.tools.hub.flow_builder.describe_doctype_for_flow",
		"category": "Flow Builder",
		"parameters": [_p("doctype", required=True, description="DocType name")],
	},
	{
		"tool_name": "get_flow_data_catalog",
		"description": (
			"For one step of a flow, list the data earlier steps offer for it to reference. "
			"Only for people who can edit the flow. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.get_flow_data_catalog",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", required=True, description="Flow id"),
			_p("node_id", required=True, description="Step id inside the flow"),
		],
	},
	{
		"tool_name": "validate_flow_draft",
		"description": (
			"Check a flow in one report: structure, unfinished steps, sensitive steps, permission gaps and preflight. "
			"Each row names the step and field and, where safe, a fix operation for update_flow_draft. "
			"mode 'publish' (default) is strict; 'draft' treats unfinished work as warnings. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.validate_flow_draft",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", required=True, description="Flow id"),
			_p("mode", description="'publish' (default) or 'draft'"),
		],
	},
]

FLOW_BUILDER_WRITE_TOOLS = [
	{
		"tool_name": "create_flow_draft",
		"description": (
			"Create a new Draft flow. It starts with one unset trigger that cannot run; pass 'trigger' to choose what "
			"starts the flow in the same call: {kind, config}, kind from list_flow_node_types (schedule with "
			"config {cron: '0 9 * * *', time_zone?}, webhook {method}, doc-event {doctype, event}, app, gateway, "
			"whatsapp, telegram). The trigger is wired to the first step that 'ops' add unless ops connect it. "
			"'ops' are the same operations as update_flow_draft. A webhook secret is set by an administrator in the "
			"canvas (open the flow, select the webhook trigger step, set Secret, save), not here. The result lists "
			"validation_problems, each with a one-line fix: apply them before offering to publish, filling required "
			"settings from the user's intent (for 'log the payload' set the End step value to {\"$from\": \"input\"}) "
			"or asking the user. If the catalogue has no step for the request, say so and name the closest steps. " + CONFIRM_RULE + " The saved result returns flow_id (the id update_flow_draft needs, "
			"never the flow name) and flow_url (/huf/flows/<flow_id>; link only that, never an agent page). Never activates. " + AFTER_SAVE_RULE
		),
		"function_path": "huf.ai.tools.hub.flow_builder.create_flow_draft",
		"category": "Flow Builder",
		"parameters": [
			_p("name", required=True, description="Flow name"),
			_p("description", description="What the flow does"),
			_p("category", description="Flow category"),
			_p("trigger", type="object", description="What starts the flow: {kind: schedule|webhook|doc-event|app|gateway|whatsapp|telegram, config?: {...}}"),
			_p("ops", type="array", description="Optional patch operations, see update_flow_draft"),
			_p("confirm", type="boolean", description=CONFIRM_PARAM),
		],
	},
	{
		"tool_name": "update_flow_draft",
		"description": (
			"Change a Draft flow with up to 50 small operations, applied all-or-nothing. Each op is an object with 'op': "
			"add_node {type, id?, config?, label?, next?} (type is the full id, e.g. 'trigger.schedule'); update_node_config {node_id, config} (null removes a key); "
			"remove_node {node_id}; connect {from, to, port?} (port: next, error, or a step field such as on_true); "
			"disconnect {from, port?, to?}; set_trigger {kind, config?} to CHANGE what starts the flow (for example schedule {cron: '0 8 * * *'} "
			"to move a daily run to 8am): it updates the existing trigger of that kind in place, or replaces a trigger of another kind, "
			"and never creates a second trigger, so use it for every 'change/switch/move the trigger' request; set_trigger {node_id} "
			"chooses among existing triggers; add_trigger {kind, config?} ADDS one more trigger beside the existing ones (only when the "
			"user wants the flow to start in two ways, e.g. also on a webhook); rename {node_id, new_id}; move {node_id, x, y}. "
			"Secrets, code steps and pre-approved tool calls cannot be set here. Active flows are refused: fork first. "
			"Step types come only from list_flow_node_types (there is no 'log' step: say so and use the closest, such as "
			"state.set or output). Never leave a required field empty; the result's validation_problems carry a fix each. flow_id is the id returned by "
			"create_flow_draft (confirm=true) or listed by list_flows, never the flow name. In connect ops 'trigger' means the flow's trigger step. After a trigger change, tell the user the result's "
			"user_message 'Trigger now: ...' line as it is, and never claim a schedule it does not state. A trigger with no step after it is "
			"reported in validation_problems (TRIGGER_NOT_CONNECTED): fix it before offering to publish. The 'trigger' argument ({kind, config?}) "
			"is the same as a leading set_trigger op. " + CONFIRM_RULE + " " + AFTER_SAVE_RULE
		),
		"function_path": "huf.ai.tools.hub.flow_builder.update_flow_draft",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", required=True, description="Draft flow id from create_flow_draft (confirm=true) or list_flows; NOT the flow name"),
			_p("ops", type="array", description="List of operations (omit when only 'trigger' is given)"),
			_p("trigger", type="object", description="Change what starts the flow in place: {kind: schedule|webhook|doc-event|app|gateway|whatsapp|telegram, config?: {...}}; same as a leading set_trigger op"),
			_p("confirm", type="boolean", description=CONFIRM_PARAM),
		],
	},
	{
		"tool_name": "fork_flow_to_draft",
		"description": (
			"Copy a flow (any status) into a new unpublished Draft with a unique name, so it can be changed safely. "
			"The original is NOT changed: an Active original stays Active and keeps running as before, and publishing "
			"the copy later does not replace or stop it. Quote the result's user_message verbatim as the first line of your reply. Then change "
			"the copy with update_flow_draft."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.fork_flow_to_draft",
		"category": "Flow Builder",
		"parameters": [_p("flow_id", required=True, description="Flow id to copy")],
	},
]

FLOW_BUILDER_PUBLISH_TOOLS = [
	{
		"tool_name": "preview_flow_publish",
		"description": (
			"Show what publishing a flow would change: added, removed and changed steps and connections against the "
			"live version, the publish validation report, sensitive steps and a fingerprint. Read-only. Call it "
			"after every saved draft change, without being asked, and show the result to the user; "
			"publish_flow_draft needs its fingerprint."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.preview_flow_publish",
		"category": "Flow Builder",
		"parameters": [_p("flow_id", required=True, description="Flow id")],
	},
	{
		"tool_name": "publish_flow_draft",
		"description": (
			"Publish a Draft flow (make it Active). Run preview_flow_publish first. The call is "
			"parked until the user approves it in the chat; any change to the flow after the preview voids the approval. "
			"Offer it only after the user agrees to publish. Publishing a draft copy of an Active flow does not "
			"replace or stop the original."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.publish_flow_draft",
		"category": "Flow Builder",
		"requires_confirmation": 1,
		"confirmation_summary_path": "huf.ai.tool_confirmation.flow_publish_summary",
		"parameters": [
			_p("flow_id", required=True, description="Draft flow id"),
			_p("fingerprint", description="Optional. If given, copy it exactly from preview_flow_publish; never invent one. A wrong value is refused before any approval card is shown. When omitted, the approval is bound to the draft as it is now."),
		],
	},
]

FLOW_BUILDER_TEST_TOOLS = [
	{
		"tool_name": "generate_flow_test_payload",
		"description": (
			"Make sample trigger payloads (typical, minimal, edge) for a flow from its trigger and DocType fields. "
			"Same flow gives the same payloads. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.generate_flow_test_payload",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", required=True, description="Flow id"),
			_p("scenarios", type="integer", description="How many payloads, 1 to 5 (default 3)"),
		],
	},
	{
		"tool_name": "dry_run_flow",
		"description": (
			"Run a flow in TEST mode only. Sends and changes are simulated and flagged; reads use real data under your "
			"permissions. Returns a per-node trace. Approval steps pause the run and are reported, never approved. "
			"Needs a finished flow. Limited runs per hour."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.dry_run_flow",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", required=True, description="Flow id"),
			_p("payload", type="object", description="Trigger payload (see generate_flow_test_payload)"),
			_p("wait", type="boolean", description="true (default) = wait for the run to finish or pause"),
		],
	},
]

# Flow diagnosis (T06-PR8): read-only traces of a failed run and a validated fix proposal. Nothing is applied here.
FLOW_BUILDER_DIAGNOSIS_TOOLS = [
	{
		"tool_name": "get_flow_run_trace",
		"description": (
			"Get a flow run's summary and its per-step tool trace (status, effect, duration, masked error), "
			"up to 50 steps. Needs read access to the run. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.get_flow_run_trace",
		"category": "Flow Builder",
		"parameters": [_p("flow_run_id", required=True, description="Flow run id")],
	},
	{
		"tool_name": "diagnose_flow_run",
		"description": (
			"Explain why a flow run failed: the failed step, a plain cause, the evidence, and a suggested "
			"update_flow_draft operation only when the fix is exact. Says so when there is no automatic fix. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.diagnose_flow_run",
		"category": "Flow Builder",
		"parameters": [_p("flow_run_id", required=True, description="Flow run id")],
	},
	{
		"tool_name": "get_agent_run_trace",
		"description": (
			"Get an agent run's status, error and tool calls (masked, up to 50). Visible to the run's owner, "
			"System Managers and users with agent.view_all. Read-only."
		),
		"function_path": "huf.ai.tools.hub.flow_builder.get_agent_run_trace",
		"category": "Flow Builder",
		"parameters": [_p("run_id", required=True, description="Agent Run id")],
	},
]

SOLUTION_MANIFEST_TOOLS = [
	{
		"tool_name": "get_solution_plan",
		"description": (
			"Show everything built in this conversation as one solution: agents, flows, apps, tools and tables. "
			"Pass flow_ids to add flows to the solution (preview unless confirm=true). Writes nothing otherwise."
		),
		"function_path": "huf.ai.flow.builder.solution.get_solution_plan",
		"category": "Flow Builder",
		"parameters": [
			_p("conversation_id", required=True, description="The current conversation id"),
			_p("flow_ids", type="array", description="Flow ids to add to the solution"),
			_p("confirm", type="boolean", description="true = add flow_ids; false (default) = preview"),
		],
	},
	{
		"tool_name": "test_solution",
		"description": (
			"Check the whole solution: validate every flow, dry-run flows in test mode (sends and changes are "
			"simulated), check agents are configured and app capabilities are valid. Nothing is published or run for real."
		),
		"function_path": "huf.ai.flow.builder.solution.test_solution",
		"category": "Flow Builder",
		"parameters": [_p("conversation_id", required=True, description="The current conversation id")],
	},
	{
		"tool_name": "deploy_solution_plan",
		"description": (
			"List the ordered steps to put the solution live (publish agents, publish flows, install apps), each with "
			"the tool and gate that runs it. Executes nothing; run each step yourself, one at a time."
		),
		"function_path": "huf.ai.flow.builder.solution.deploy_solution_plan",
		"category": "Flow Builder",
		"parameters": [_p("conversation_id", required=True, description="The current conversation id")],
	},
]

SOLUTION_ASSET_TOOLS = [
	{
		"tool_name": "propose_procedure",
		"description": (
			"Preview turning a flow (flow_id) or a finished agent run (agent_run) into a deterministic Draft procedure. "
			"Read-only; says why a flow cannot be converted."
		),
		"function_path": "huf.ai.tools.hub.solution_assets.propose_procedure",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", description="Flow id (use this or agent_run)"),
			_p("agent_run", description="Agent run id (use this or flow_id)"),
		],
	},
	{
		"tool_name": "create_procedure_from_proposal",
		"description": (
			"Create the Draft procedure for a proposal from propose_procedure. confirm=false (default) previews. "
			"Never activates it; returns the validation check result."
		),
		"function_path": "huf.ai.tools.hub.solution_assets.create_procedure_from_proposal",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", description="Flow id (use this or agent_run)"),
			_p("agent_run", description="Agent run id (use this or flow_id)"),
			_p("procedure_id", description="Optional procedure id"),
			_p("procedure_name", description="Optional name (agent run source)"),
			_p("procedure_graph", type="object", description="Optional edited graph from the proposal (agent run source)"),
			_p("confirm", type="boolean", description="true = create; false (default) = preview"),
		],
	},
	{
		"tool_name": "draft_skill",
		"description": (
			"Create a Draft skill from instructions and existing tools. Skills hold text and tool names only, never code. "
			"confirm=false (default) previews."
		),
		"function_path": "huf.ai.tools.hub.solution_assets.draft_skill",
		"category": "Flow Builder",
		"parameters": [
			_p("name", required=True, description="Skill title"),
			_p("instructions", required=True, description="What the skill tells the agent to do"),
			_p("tools", type="array", description="Existing tool names to attach"),
			_p("description", description="Short description"),
			_p("confirm", type="boolean", description="true = create; false (default) = preview"),
		],
	},
	{
		"tool_name": "propose_eval_cases",
		"description": (
			"Make regression test cases for a flow or agent as data (input plus pass/fail criteria). Saved only when "
			"you name an existing evaluation dataset and pass confirm=true."
		),
		"function_path": "huf.ai.tools.hub.solution_assets.propose_eval_cases",
		"category": "Flow Builder",
		"parameters": [
			_p("flow_id", description="Flow id (use this or agent)"),
			_p("agent", description="Agent name (use this or flow_id)"),
			_p("n", type="integer", description="How many cases (default 5, max 20)"),
			_p("dataset", description="Existing evaluation dataset to save into"),
			_p("confirm", type="boolean", description="true = save into dataset; false (default) = preview"),
		],
	},
]


FLOW_BUILDER_TOOLS = (
	FLOW_BUILDER_READ_TOOLS
	+ FLOW_BUILDER_WRITE_TOOLS
	+ FLOW_BUILDER_DIAGNOSIS_TOOLS
	+ FLOW_BUILDER_TEST_TOOLS
	+ SOLUTION_ASSET_TOOLS
	+ SOLUTION_MANIFEST_TOOLS
	+ FLOW_BUILDER_PUBLISH_TOOLS
)
