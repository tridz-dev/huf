"""``knowledge.search`` node: search one Knowledge Source as the run's user.

Config: ``query`` (expression resolved against the run context), ``knowledge_source`` (name),
``top_k`` (1..MAX_TOP_K, default 5), ``filters`` (optional metadata dict).
Output ``{"passages": [{"text", "title", "score", "source", "chunk_id", "ref"}, ...]}``.

Policy:
* The AI kill switch applies (site ``huf_ai_disabled`` or a ``huf_ai_feature_map`` provider): a switched-off
  site fails the step with reason ``ai_disabled``; the run's budget deadline is checked too when present.
* The run's user must have read permission on the Knowledge Source; nothing uses ``ignore_permissions``.
* ``result`` (what the trace stores) is PII-masked; the query is masked as a whole. ``output`` carries
  the passages unmasked for later steps.
"""

from __future__ import annotations

import frappe

from huf.ai.flow.support.pii_mask import mask_pii
from huf.ai.knowledge.api.safe_input import MAX_QUERY_CHARS
from huf.ai.knowledge.retriever import knowledge_search
from huf.ai.run_budget import AI_DISABLED, AIDisabled, RunBudgetExceeded, assert_ai_enabled

NODE_TYPE = "knowledge.search"
KEYS = frozenset({"query", "knowledge_source", "top_k", "filters"})
DEFAULT_TOP_K = 5
MAX_TOP_K = 20
PASSAGE_KEYS = ("text", "title", "score", "source", "chunk_id", "ref")


def _failed(message: str, reason: str | None = None) -> dict:
	out = {"status": "failed", "error": message}
	if reason:
		out["reason_code"] = reason
	return out


def _ai_block(run_ctx) -> dict | None:
	"""A failed result when AI is switched off or the run budget is spent, else None."""
	try:
		assert_ai_enabled(getattr(run_ctx, "agent", None))
		budget = getattr(run_ctx, "budget", None)
		if budget is not None:
			budget.check_deadline()
	except AIDisabled:
		return _failed("AI features are switched off on this site, so this search did not run.", AI_DISABLED)
	except RunBudgetExceeded:
		return _failed("This run has used up its time budget, so this search did not run.", "run_budget_exceeded")
	return None


def _top_k(value) -> int | str:
	if value is None:
		return DEFAULT_TOP_K
	if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_TOP_K:
		return f"Set how many results to return as a whole number from 1 to {MAX_TOP_K}."
	return value


def _source_error(source) -> str | None:
	if not isinstance(source, str) or not source:
		return "Choose the knowledge source this step should search."
	if not frappe.db.exists("Knowledge Source", source):
		return f'The knowledge source "{source}" does not exist. Open the step and pick it again.'
	if not frappe.has_permission("Knowledge Source", "read", source):
		return f'You do not have permission to search the knowledge source "{source}". Ask an admin for access.'
	return None


def exec_knowledge_search(node: dict, config: dict, context, run_ctx) -> dict:
	unknown = sorted(set(config) - KEYS)
	if unknown or "query" not in config or "knowledge_source" not in config:
		return _failed("Set the search text and knowledge source, and remove any settings this step does not use.")
	if blocked := _ai_block(run_ctx):
		return blocked
	top_k = _top_k(config.get("top_k"))
	if isinstance(top_k, str):
		return _failed(top_k)
	source = config["knowledge_source"]
	if error := _source_error(source):
		return _failed(error)
	query = context.resolve(config["query"])
	if not isinstance(query, str) or not query.strip():
		return _failed("The search text is empty. Check the value this step searches for.")
	query = query[:MAX_QUERY_CHARS]  # longer text is cut, as for the agent tool
	filters = context.resolve(config["filters"]) if "filters" in config else None
	if filters is not None and not isinstance(filters, dict):
		return _failed("Set the search filters as field and value pairs.")

	rows = knowledge_search(query=query, knowledge_source=source, top_k=top_k, filters=filters)
	passages = [{k: row.get(k) for k in PASSAGE_KEYS} for row in (rows or [])[:top_k]]
	output = {"passages": passages}
	masked = mask_pii({"query": query, "passages": passages}, extra_fields=("query",))
	result = masked if masked is not None else {"query": "[masked]", "passages_count": len(passages)}
	return {"status": "success", "result": result, "output": output}


# --- Visual ingestion pipeline (T02-PR22) -------------------------------------------------------------------
# ``knowledge.stage.<name>`` steps are generated from the ingestion stage registry. The Flow is only an editor:
# applying it writes the Knowledge Source's stage rows (see ``huf.ai.knowledge.pipeline.flow_compile``), and the
# indexer never reads Flow. Running such a flow just passes data through.

STAGE_PREFIX = "knowledge.stage."
TRIGGER_INPUT_ADDED = "knowledge.trigger.input_added"
_JSON_TYPES = {"string": "string", "integer": "integer", "number": "number", "boolean": "boolean", "object": "object", "array": "array"}


def stage_config_json_schema(stage_cls) -> dict:
	"""JSON Schema for a stage node's ``config`` from the stage's ``config_schema``, plus row-level settings."""
	props: dict = {
		"enabled": {"type": "boolean", "default": True, "description": "Turn the stage off without removing it."},
		"on_error": {"enum": ["fail", "skip", "warn"], "default": "fail", "description": "What to do when this stage fails."},
	}
	required = []
	for key, spec in (stage_cls.config_schema or {}).items():
		prop = {"type": _JSON_TYPES.get(spec.get("type", "string"), "string")}
		if "enum" in spec:
			prop["enum"] = list(spec["enum"])
		if "default" in spec:
			prop["default"] = spec["default"]
		props[key] = prop
		if spec.get("required"):
			required.append(key)
	schema = {"type": "object", "properties": props, "additionalProperties": False}
	if required:
		schema["required"] = required
	return schema


def generated_node_types() -> dict:
	"""``NodeType`` entries for the ingestion trigger and one step per registered stage."""
	from huf.ai.flow.catalog.node_registry import NodeType
	from huf.ai.knowledge.pipeline.registry import get_registry

	handler = "huf.ai.flow.nodes.knowledge.stage_passthrough"
	out = {
		TRIGGER_INPUT_ADDED: NodeType(
			type=TRIGGER_INPUT_ADDED, app="huf", label="Knowledge Input Added", category="Knowledge", icon="file-input",
			description="Start of an ingestion pipeline: runs for each document added to a knowledge source.",
			config_schema={"type": "object", "properties": {}, "additionalProperties": False}, handler=handler, routing="next", generated=True,
		)
	}
	for name, cls in sorted(get_registry().items()):
		type_id = STAGE_PREFIX + name
		out[type_id] = NodeType(
			type=type_id, app="huf", label=name.replace("_", " ").capitalize(), category="Knowledge", icon="workflow",
			description=f"Ingestion stage ({cls.phase} phase).", config_schema=stage_config_json_schema(cls),
			handler=handler, routing="next", generated=True,
		)
	return out


def stage_passthrough(ctx) -> dict:
	"""Ingestion steps are configuration; running the flow does nothing to documents."""
	return {"status": "success", "output": {"note": "Ingestion stages run from the knowledge source, not from this flow."}}


def _apply_guard(flow_id: str, knowledge_source: str) -> dict:
	if not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(frappe._("Flow not found"), frappe.DoesNotExistError)
	if not frappe.db.exists("Knowledge Source", knowledge_source):
		frappe.throw(frappe._("Knowledge source not found"), frappe.DoesNotExistError)
	if not frappe.has_permission("Flow Definition", "read", doc=flow_id) or not frappe.has_permission(
		"Knowledge Source", "write", doc=knowledge_source
	):
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
	import json

	raw = frappe.db.get_value("Flow Definition", flow_id, "definition_json")
	return json.loads(raw) if isinstance(raw, str) and raw else (raw or {})


@frappe.whitelist()
def preview_flow_stages(flow_id: str, knowledge_source: str) -> list[dict]:
	"""The stage rows this flow would write; nothing is saved."""
	from huf.ai.flow.app_scope.api_guards import guard_huf_only
	from huf.ai.knowledge.pipeline.flow_compile import FlowCompileError, compile_flow_to_stage_rows

	guard_huf_only()  # knowledge sources are Huf-wide, not part of any app's flows
	graph = _apply_guard(flow_id, knowledge_source)
	try:
		return compile_flow_to_stage_rows(graph)
	except FlowCompileError as exc:
		frappe.throw(str(exc), frappe.ValidationError)


@frappe.whitelist(methods=["POST"])
def apply_flow_to_source(flow_id: str, knowledge_source: str) -> dict:
	"""Replace the source's ingestion stages with the flow's chain (one-way). Needs write on the source."""
	from huf.ai.flow.app_scope.api_guards import guard_huf_only

	guard_huf_only()
	if not frappe.has_permission("Knowledge Source", "write", knowledge_source):
		frappe.throw(frappe._("Not permitted to edit this knowledge source"), frappe.PermissionError)
	rows = preview_flow_stages(flow_id, knowledge_source)
	doc = frappe.get_doc("Knowledge Source", knowledge_source)
	doc.set("pipeline_stages", [])
	for row in rows:
		doc.append("pipeline_stages", row)
	doc.save()
	return {"knowledge_source": knowledge_source, "stages": [r["stage"] for r in rows], "pipeline_version": doc.pipeline_version}
