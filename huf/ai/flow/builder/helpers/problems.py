"""Problems the Hub flow builder reports in the same call that saved (or previewed) a draft.

Each problem is ``{node_id, field, code, message, fix}``: what is unfinished and one line saying how to fix it,
so the model repairs the draft instead of only offering help. Pure apart from the validator it is given.
"""

from __future__ import annotations

OUTPUT_FIX = (
	"Set the End (output) step's value with update_node_config, for example {\"$from\": \"input\"} to return the "
	"whole trigger payload or {\"$from\": \"input.<field>\"} for one field. Ask the user when their intent is unclear."
)
SECRET_FIX = (
	"Cannot be set by the builder: tell the user to open the flow in the canvas, select the webhook trigger step, "
	"set Secret (32 to 256 characters), and save."
)
_BY_STEP = {("output", "value"): OUTPUT_FIX, ("trigger.webhook", "secret"): SECRET_FIX}
_BY_CODE = {
	"UNSET_TRIGGER": "Replace the trigger with set_trigger {kind, config}, e.g. kind 'webhook' or 'schedule'.",
	"NO_TRIGGER": "Add a trigger with set_trigger {kind, config}.",
	"TRIGGER_NOT_CONNECTED": (
		"Connect the trigger to the first step with connect {from: <trigger id>, to: <first step id>}. If it is a leftover "
		"duplicate (for example after changing the schedule), remove it or change the real trigger with set_trigger instead."
	),
	"UNREACHABLE_NODE": "Connect it from an earlier step with a connect op, or remove_node it.",
}


def fix_for(code: str, node_type: str | None, field: str | None) -> str:
	"""One line saying how to repair a problem."""
	leaf = (field or "").split(".")[-1]
	known = _BY_STEP.get((node_type, leaf))
	if known:
		return known
	if code in _BY_CODE:
		return _BY_CODE[code]
	if leaf and leaf not in ("config", "type"):
		return f"Set {leaf} on this step with update_node_config {{node_id, config: {{{leaf}: ...}}}}, from the user's request, or ask the user."
	return "Fix this step with update_flow_draft (update_node_config, connect or remove_node), or ask the user."


def _node_types(graph: dict) -> dict:
	return {n.get("id"): n.get("type") for n in (graph or {}).get("nodes") or [] if isinstance(n, dict)}


def problems_for(graph: dict, validation, describe) -> list[dict]:
	"""Problems of a ``FlowValidation`` (publish mode); ``describe(graph, error)`` words a structural error."""
	from huf.ai.graph.validation.flow_validation import _issue_field

	types = _node_types(graph)
	rows = [(e.node_id, _issue_field(e), e.code, describe(graph, e)) for e in validation.errors]
	rows += [(i.node_id, i.field, i.code, i.message) for i in validation.issues]
	out = []
	for node_id, field, code, message in rows:
		node_type = types.get(node_id)
		out.append(
			{
				"node_id": node_id,
				"field": field,
				"code": code,
				"message": message,
				"fix": fix_for(code, node_type, field),
			}
		)
	return out
