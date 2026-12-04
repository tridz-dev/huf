"""Read-only flow discovery for the Hub Orchestrator.

Every function here is a lookup. Nothing writes a Flow Definition. Results are
bounded (``MAX_ROWS`` items, ``MAX_TEXT`` characters per description) so one
tool call cannot flood the model's context, and ordering is deterministic.
Webhook secrets and trigger sample payloads are always removed, whatever the
caller's rights: the Hub reads structure, not credentials.
"""

import json

import frappe
from frappe import _

from huf.ai.flow.builder import flow_lookup, node_hints, trigger_catalog

from huf.ai.flow.support.redact import drop_webhook_secrets
from huf.ai.flow.support.trigger_sample import drop_samples

MAX_ROWS = 50
MAX_TEXT = 2048
FLOW_STATUSES = ("Draft", "Active", "Archived")


def _result(items, truncated=False, **extra):
	return {"ok": True, "items": items, "truncated": bool(truncated), **extra}


def clamp_limit(limit) -> int:
	"""Row cap for one call: an integer in 1..MAX_ROWS, default MAX_ROWS."""
	try:
		value = int(limit)
	except (TypeError, ValueError):
		return MAX_ROWS
	return max(1, min(value, MAX_ROWS))


def truncate_text(text, limit: int = MAX_TEXT) -> str:
	text = "" if text is None else str(text)
	return text if len(text) <= limit else text[: limit - 1] + "…"


def _matches(query, *values) -> bool:
	if not query:
		return True
	needle = str(query).strip().lower()
	return any(needle in str(value or "").lower() for value in values)


def _flow_readable(flow_id: str) -> bool:
	"""Per-flow check: the flow's own read permission plus the app-scope guard. Never raises."""
	from huf.ai.flow.app_scope.api_guards import guard_flow

	try:
		guard_flow(flow_id, "view")
	except frappe.PermissionError:
		return False
	return bool(frappe.has_permission("Flow Definition", "read", doc=flow_id))


def list_flows(status: str | None = None, query: str | None = None, limit=MAX_ROWS) -> dict:
	"""Flows the caller may read, newest first. ``status`` is one of Draft/Active/Archived."""
	if status and status not in FLOW_STATUSES:
		frappe.throw(_("Unknown flow status: {0}").format(status), frappe.ValidationError)
	cap = clamp_limit(limit)
	filters = {"status": status} if status else {}
	# Over-fetch by one so truncation is known; permission filtering happens per row below.
	rows = frappe.get_list(
		"Flow Definition",
		filters=filters,
		fields=["name", "flow_name", "status", "version", "category", "description", "owner_app"],
		order_by="modified desc, name asc",
		limit_page_length=MAX_ROWS * 4,
	)
	items = []
	for row in rows:
		if not _matches(query, row.name, row.flow_name, row.description):
			continue
		if not _flow_readable(row.name):
			continue
		items.append(
			{
				"flow_id": row.name,
				"flow_name": row.flow_name,
				"status": row.status,
				"version": row.version,
				"category": row.category,
				"description": truncate_text(row.description),
				"flow_url": flow_lookup.flow_url(row.name),
				"app_owned": bool(row.owner_app),
			}
		)
		if len(items) > cap:
			break
	return _result(items[:cap], truncated=len(items) > cap)


def _load_graph(doc) -> dict:
	raw = doc.definition_json
	graph = json.loads(raw) if isinstance(raw, str) and raw else (raw or {})
	return graph if isinstance(graph, dict) else {}


def _edges(nodes: list) -> list[dict]:
	edges = []
	for node in nodes:
		nxt = node.get("next")
		targets = nxt if isinstance(nxt, list) else [nxt] if nxt else []
		for target in targets:
			if isinstance(target, dict):
				target = target.get("node") or target.get("to") or target.get("id")
			if target:
				edges.append({"from": node.get("id"), "to": target})
		if node.get("on_error"):
			edges.append({"from": node.get("id"), "to": node.get("on_error"), "port": "error"})
	return edges


def get_flow(flow_id: str) -> dict:
	"""One flow's structure: nodes (id, type, label), edges, entry and how much is unfinished.

	Webhook secrets and sample payloads are removed for every caller. Config values are
	not returned either, so credentials and prompts stay out of the Hub's context.
	"""
	from huf.ai.graph.validation.flow_validation import unfinished_count

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		flow_lookup.throw_not_found(flow_id)
	if not _flow_readable(flow_id):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	doc = frappe.get_doc("Flow Definition", flow_id)
	graph = drop_samples(drop_webhook_secrets(_load_graph(doc)))
	nodes = [n for n in (graph.get("nodes") or []) if isinstance(n, dict)][: MAX_ROWS * 4]
	return {
		"ok": True,
		"flow": {
			"flow_id": doc.name,
			"flow_name": doc.flow_name,
			"status": doc.status,
			"version": doc.version,
			"description": truncate_text(doc.description),
			"flow_url": flow_lookup.flow_url(doc.name),
		},
		"entry": graph.get("entry"),
		"nodes": [
			{
				"id": n.get("id"),
				"type": n.get("type"),
				"label": truncate_text(n.get("label") or n.get("title") or "", 200),
			}
			for n in nodes
		],
		"edges": _edges(nodes),
		"truncated": len(graph.get("nodes") or []) > len(nodes),
		"unfinished_count": unfinished_count(doc.definition_json),
	}


def _routing_of(descriptor) -> dict:
	routing = descriptor.get("routing") or {}
	return {"mode": "next" if routing.get("next") else "terminal", "on_error": bool(routing.get("on_error"))}


def _field_rows(fields) -> list[dict]:
	rows = []
	for f in fields[:MAX_ROWS]:
		row = {
			"name": f["name"],
			"type": f.get("type"),
			"required": bool(f.get("required")),
			"description": truncate_text(f.get("description"), 400),
		}
		if f.get("options"):
			row["options"] = list(f["options"])
		rows.append(row)
	return rows


def _summary(type_id: str, descriptor: dict) -> dict:
	fields = descriptor.get("config_schema") or []
	item = {
		"type": type_id,
		"label": descriptor.get("label") or type_id,
		"category": descriptor.get("category") or "other",
		"description": truncate_text(descriptor.get("description", "") + node_hints.TYPE_HINTS.get(type_id, ""), 400),
		"routing": _routing_of(descriptor),
		"required_config": sorted(f["name"] for f in fields if f.get("required")),
		"config_fields": sorted(f["name"] for f in fields)[:MAX_ROWS],
	}
	options = node_hints.option_map(fields)
	if options:
		item["config_options"] = options
	if type_id in node_hints.EXAMPLES:
		item["example_config"] = dict(node_hints.EXAMPLES[type_id])
	extras = trigger_catalog.trigger_extras(type_id)
	if extras["is_trigger"]:
		extras["config_schema"] = _field_rows(fields or extras.get("fields") or [])
		item["required_config"] = sorted(r["name"] for r in extras["config_schema"] if r["required"])
		item["config_fields"] = sorted(r["name"] for r in extras["config_schema"])
		if node_hints.option_map(extras["config_schema"]):
			item["config_options"] = node_hints.option_map(extras["config_schema"])
	extras.pop("fields", None)
	return {**item, **extras}


def _app_type_summary(node_type) -> dict:
	"""A step type an installed app declared through ``huf_flow_nodes`` (JSON-schema config, no UI descriptor)."""
	schema = node_type.config_schema or {}
	fields = sorted((schema.get("properties") or {}).keys())
	return {
		"type": node_type.type,
		"label": node_type.label,
		"category": node_type.category or "other",
		"description": "",
		"routing": {"mode": node_type.routing},
		"required_config": sorted(schema.get("required") or []),
		"config_fields": fields[:MAX_ROWS],
		"is_trigger": str(node_type.type).startswith("trigger."),
	}


_STOP_WORDS = frozenset({"the", "and", "for", "with", "that", "this", "flow", "flows", "step", "steps", "type", "types", "a", "an", "to", "of", "on", "in"})


def _query_score(query: str, item: dict) -> int:
	"""How well an item matches the query; 0 = no match. A hit in the type, label or trigger keywords counts most."""
	strong = " ".join(str(item.get(k) or "") for k in ("type", "label", "trigger_kind", "search_text")).lower()
	weak = " ".join(str(item.get(k) or "") for k in ("description", "category", "summary", "use_when")).lower()
	needle = query.strip().lower()
	score = 0
	if needle in strong:
		score += 100
	elif needle in weak:
		score += 40
	for word in (w for w in needle.replace(",", " ").split() if w not in _STOP_WORDS):
		score += 10 if word in strong else 3 if word in weak else 0
	return score


def _all_step_types() -> list[dict]:
	from huf.ai.flow.catalog.node_registry import registered_types
	from huf.ai.flow.support.node_schemas import build_node_schemas

	items = [_summary(type_id, descriptor) for type_id, descriptor in sorted(build_node_schemas().items())]
	known = {item["type"] for item in items}
	for type_id, node_type in sorted(registered_types().items()):
		if type_id not in known:
			items.append(_app_type_summary(node_type))
	items.sort(key=lambda item: item["type"])
	return items


def _public(items: list[dict]) -> list[dict]:
	return [{k: v for k, v in item.items() if k != "search_text"} for item in items]


def list_node_types(category: str | None = None, query: str | None = None) -> dict:
	"""Every step type a flow may contain, built-in and app-supplied, trimmed for prompts.

	Trigger types (``is_trigger`` true, category ``trigger``) carry their config schema, an example, notes and
	their output ports. ``category`` is an exact (case-insensitive) match and unknown values are an error that
	lists the valid ones; ``query`` is free text matched against type, label, description and category.
	"""
	items = _all_step_types()
	categories = sorted({item["category"] for item in items})
	if category:
		wanted = str(category).strip().lower()
		items = [item for item in items if item["category"].lower() == wanted]
		if not items:
			frappe.throw(
				_("Unknown step category '{0}'. Valid categories: {1}. Omit category to list every step type.").format(
					category, ", ".join(categories)
				),
				frappe.ValidationError,
			)
	if query and str(query).strip():
		scored = [(_query_score(str(query), item), item) for item in items]
		scored = [(score, item) for score, item in scored if score]
		scored.sort(key=lambda pair: (-pair[0], pair[1]["type"]))
		items = [item for _score, item in scored]
	extra = {"step_types_note": node_hints.STEP_TYPES_NOTE, "categories": categories, "trigger_help": trigger_catalog.USAGE_NOTE, "manual_help": trigger_catalog.MANUAL_NOTE}
	if query and not items:
		extra["hint"] = _("No step type matches '{0}'. Try one word, or filter by category: {1}.").format(query, ", ".join(categories))
	truncated = len(items) > MAX_ROWS
	if truncated:  # triggers are never the rows that get cut
		triggers = [i for i in items if i["is_trigger"]]
		items = triggers + [i for i in items if not i["is_trigger"]][: max(MAX_ROWS - len(triggers), 0)]
		if not query:
			items.sort(key=lambda item: item["type"])
	return _result(_public(items[:MAX_ROWS]), truncated=truncated, **extra)


def describe_node_type(node_type: str) -> dict:
	"""One step type in full: description and each config field with its type and requirement."""
	from huf.ai.flow.support.node_schemas import build_node_schemas

	schemas = build_node_schemas()
	resolved = node_type if node_type in schemas else trigger_catalog.resolve_trigger_type(node_type)
	descriptor = schemas.get(resolved or "")
	if not descriptor:
		frappe.throw(
			trigger_catalog.unknown_step_message(node_type, trigger_catalog.suggest_step_type(node_type, schemas)),
			frappe.ValidationError,
		)
	node_type = resolved
	config_fields = descriptor.get("config_schema") or []
	return {
		"ok": True,
		"type": node_type,
		"label": descriptor.get("label") or node_type,
		"description": truncate_text((descriptor.get("description") or "") + node_hints.TYPE_HINTS.get(node_type, "")),
		"fields": _field_rows(config_fields),
		**({"example_config": dict(node_hints.EXAMPLES[node_type])} if node_type in node_hints.EXAMPLES else {}),
		"routing": _routing_of(descriptor),
		"truncated": len(config_fields) > MAX_ROWS,
		**trigger_catalog.trigger_extras(node_type),
	}


def list_gateways(query: str | None = None, limit=MAX_ROWS) -> dict:
	"""Gateways (chat and messaging channels) the caller may read: name, type and status. Read-only.

	A send.message step names one of these in its ``gateway`` setting. Gateways the caller cannot read are
	never listed, and an empty list says so without revealing whether any exist.
	"""
	cap = clamp_limit(limit)
	rows = frappe.get_list(
		"Gateway",
		fields=["name", "provider", "is_enabled", "connection_state"],
		order_by="name asc",
		limit_page_length=MAX_ROWS * 4,
	)
	items = []
	for row in rows:
		if not _matches(query, row.name, row.provider):
			continue
		if not frappe.has_permission("Gateway", "read", doc=row.name):
			continue
		items.append(
			{
				"gateway": row.name,
				"type": row.provider,
				"status": "Enabled" if row.is_enabled else "Disabled",
				"connection_state": row.connection_state or None,
			}
		)
	extra = {}
	if not items:
		extra["hint"] = _("No gateway you can read matches. A gateway is set up in Huf under Gateways; ask an administrator if none is visible to you.")
	return _result(items[:cap], truncated=len(items) > cap, **extra)


def list_step_tools(query: str | None = None, limit=MAX_ROWS) -> dict:
	"""Tools a flow tool-call step may use, with their effect class (reads/changes/sends).

	``requires_confirmation`` is True for anything that is not a read: a run that calls it
	needs the usual approval path, and the Hub must say so to the user.
	"""
	from huf.ai.flow.listing.tools import list_flow_tools

	cap = clamp_limit(limit)
	matched = []
	for tool in list_flow_tools():
		if not _matches(query, tool.get("name"), tool.get("label"), tool.get("description")):
			continue
		matched.append(
			{
				"name": tool.get("name"),
				"label": tool.get("label"),
				"description": truncate_text(tool.get("description"), 400),
				"source": tool.get("source"),
				"effect": tool.get("effect"),
				"requires_confirmation": tool.get("effect") != "reads",
				"required_params": sorted((tool.get("params_json_schema") or {}).get("required") or []),
			}
		)
	matched.sort(key=lambda t: (t["effect"] != "reads", t["name"] or ""))
	return _result(matched[:cap], truncated=len(matched) > cap)


def describe_doctype_for_flow(doctype: str) -> dict:
	"""Fields a flow can read from a DocType. Returns nothing the caller cannot read."""
	from huf.ai.flow.catalog.doc_fields import doctype_fields

	if not doctype or not frappe.db.exists("DocType", doctype):
		frappe.throw(_("Unknown DocType: {0}").format(doctype), frappe.DoesNotExistError)
	if not frappe.has_permission(doctype, "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	meta = frappe.get_meta(doctype)
	fields = doctype_fields(meta.fields)
	return _result(fields[:MAX_ROWS], truncated=len(fields) > MAX_ROWS, doctype=doctype)


def get_flow_data_catalog(flow_id: str, node_id: str) -> dict:
	"""The data a step can reference: earlier steps and their outputs (editors of the flow only)."""
	from huf.ai.flow.catalog.api import get_data_catalog

	catalog = get_data_catalog(flow_id, node_id)
	steps = list(catalog.get("steps") or [])
	catalog["steps"] = steps[:MAX_ROWS]
	catalog["truncated"] = len(steps) > MAX_ROWS
	return {"ok": True, **catalog}
