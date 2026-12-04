"""Extra guidance the Hub flow builder shows next to step types. Pure data: no database, no session."""

from __future__ import annotations

#: Appended to the step type's description in discovery.
TYPE_HINTS = {
	"send.message": (
		" gateway must be the name of a Gateway you can read: call list_gateways for the names, types and status. "
		"category is 'marketing' or 'service'. Give exactly one of text or template."
	),
}

#: A complete, valid-shaped config for types where the allowed values are not obvious.
EXAMPLES = {
	"send.message": {"gateway": "<name from list_gateways>", "recipient": "$member", "text": "Good morning", "category": "service"},
}

STEP_TYPES_NOTE = (
	"list_flow_node_types is the only source of valid step types: use these ids exactly. Do not invent types "
	"(there is no 'log' or 'data.log' step). To record or compute a value use state.set (Set State) or transform "
	"(Transform Data); to finish a flow use output (End); to tell someone use send.message or a tool.call with a "
	"sending tool from list_flow_step_tools. Fields with 'options' accept only those values."
)


def option_map(fields) -> dict:
	"""``{field: [allowed values]}`` for every select field of a step type."""
	return {f["name"]: list(f["options"]) for f in fields if f.get("options")}
