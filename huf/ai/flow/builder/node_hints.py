"""Extra guidance the Hub flow builder shows next to step types. Pure data: no database, no session."""

from __future__ import annotations

#: Appended to the step type's description in discovery.
TYPE_HINTS = {
	"output": " REQUIRED: value is what the flow returns; a flow whose End step has no value cannot be published. Use {\"$from\": \"input\"} for the trigger payload.",
	"state.set": " key and value are both required. Use {\"$from\": \"input\"} or {\"$from\": \"input.<field>\"} to store trigger data.",
	"send.message": (
		" gateway must be the name of a Gateway you can read: call list_gateways for the names, types and status. "
		"category is 'marketing' or 'service'. Give exactly one of text or template."
	),
}

#: A complete, valid-shaped config for types where the allowed values are not obvious.
EXAMPLES = {
	"output": {"value": {"$from": "input"}},
	"state.set": {"key": "last_payload", "value": {"$from": "input"}},
	"send.message": {"gateway": "<name from list_gateways>", "recipient": "$member", "text": "Good morning", "category": "service"},
}

STEP_TYPES_NOTE = (
	"list_flow_node_types is the only source of valid step types: use these ids exactly. Do not invent types "
	"(there is no 'log' or 'data.log' step). To record or compute a value use state.set (Set State) or transform "
	"(Transform Data); to finish a flow use output (End); to tell someone use send.message or a tool.call with a "
	"sending tool from list_flow_step_tools. Fields with 'options' accept only those values. "
	"Required settings are listed in required_config and must never be left empty: fill them from the user's intent or ask. "
	"VALUES: reference earlier data as {\"$from\": \"input\"} (the trigger payload) or {\"$from\": \"input.<field>\"} or "
	"{\"$from\": \"<step_id>.<field>\"}; text with data is {\"$template\": \"Got {n}\", \"vars\": {\"n\": {\"$from\": \"input.name\"}}}. "
	"The forms {{trigger.body}}, {{$json}} and {{var}} do NOT work (they are stored as literal text). "
	"If the user asks for something with no step (for example 'log'), say so plainly, query list_flow_node_types for "
	"log, record, store, debug and notify first, then name the closest real steps (usually state.set, transform, "
	"output, send.message) and build with them or ask which they prefer."
)


def option_map(fields) -> dict:
	"""``{field: [allowed values]}`` for every select field of a step type."""
	return {f["name"]: list(f["options"]) for f in fields if f.get("options")}
