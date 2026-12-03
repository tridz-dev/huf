"""Whitelisted API and helpers for Knowledge Source metadata schemas."""

from __future__ import annotations

import json

import frappe
from frappe import _

from huf.ai.knowledge.metadata_schema import (
	MetadataSchemaError,
	describe_schema_text,
	normalize_schema,
)

SAMPLE_INPUT_ROWS = 200
SAMPLE_VALUES_PER_FIELD = 10


def schema_from_rows(rows) -> list[dict]:
	"""Normalized schema from Knowledge Metadata Field rows/dicts. Raises MetadataSchemaError."""
	raw = []
	for r in rows or []:
		get = r.get if isinstance(r, dict) else (lambda k, d=None, _r=r: getattr(_r, k, d))
		raw.append(
			{
				"fieldname": get("fieldname"),
				"label": get("label"),
				"type": get("type"),
				"allowed_values": get("allowed_values"),
				"operators": get("operators"),
				"source": get("source"),
				"required": get("required"),
				"description": get("description"),
			}
		)
	return normalize_schema(raw)


def get_schema(source: str) -> tuple[list[dict], bool]:
	"""``(schema, enforce_schema)`` for a Knowledge Source name (no permission check)."""
	rows = frappe.get_all(
		"Knowledge Metadata Field",
		filters={"parent": source, "parenttype": "Knowledge Source", "parentfield": "metadata_fields"},
		fields=["fieldname", "label", "type", "allowed_values", "operators", "source", "required", "description"],
		order_by="idx asc",
		ignore_permissions=True,
	)
	if not rows:
		return [], False
	enforce = bool(frappe.db.get_value("Knowledge Source", source, "enforce_schema"))
	try:
		return schema_from_rows(rows), enforce
	except MetadataSchemaError:
		return [], False


def apply_schema_to_doc(doc) -> None:
	"""Knowledge Source.validate: validate and normalize the child table in place."""
	rows = doc.get("metadata_fields") or []
	if not rows:
		return
	try:
		schema = schema_from_rows(rows)
	except MetadataSchemaError as exc:
		frappe.throw(_("Invalid metadata schema: {0}").format(exc))
	for row, field in zip(rows, schema, strict=True):
		row.fieldname = field["fieldname"]
		row.label = field["label"]
		row.operators = ", ".join(field["operators"])
		row.allowed_values = "\n".join(str(v) for v in field["allowed_values"])


def sample_values(source: str, schema: list[dict]) -> dict[str, list]:
	"""Distinct string values seen in recent inputs, capped (never for enum fields)."""
	wanted = {f["fieldname"] for f in schema if f["type"] == "string"}
	if not wanted:
		return {}
	rows = frappe.get_all(
		"Knowledge Input",
		filters={"knowledge_source": source, "metadata_json": ("is", "set")},
		fields=["metadata_json"],
		order_by="modified desc",
		limit_page_length=SAMPLE_INPUT_ROWS,
		ignore_permissions=True,
	)
	seen: dict[str, list] = {name: [] for name in wanted}
	for row in rows:
		try:
			data = json.loads(row.metadata_json or "{}")
		except ValueError:
			continue
		for name in wanted:
			value = data.get(name) if isinstance(data, dict) else None
			if isinstance(value, str) and value and value not in seen[name]:
				if len(seen[name]) < SAMPLE_VALUES_PER_FIELD:
					seen[name].append(value[:80])
	return {k: v for k, v in seen.items() if v}


def describe_for_agent(source: str) -> str:
	"""Prompt-ready field listing for a source, or '' when it has no schema."""
	schema, enforce = get_schema(source)
	if not schema:
		return ""
	text = describe_schema_text(schema, sample_values(source, schema))
	note = "strict: unknown fields are rejected" if enforce else "advisory"
	return f"Filterable metadata fields ({note}):\n{text}"


@frappe.whitelist()
def describe_schema(source: str) -> dict:
	"""Metadata schema, enforcement flag and sampled values. Requires read on the source."""
	if not frappe.db.exists("Knowledge Source", source):
		frappe.throw(_("Knowledge Source {0} does not exist").format(source), frappe.DoesNotExistError)
	if not frappe.has_permission("Knowledge Source", "read", doc=source):
		frappe.throw(_("Not permitted to read Knowledge Source {0}").format(source), frappe.PermissionError)
	schema, enforce = get_schema(source)
	return {
		"source": source,
		"enforce_schema": enforce,
		"fields": schema,
		"sample_values": sample_values(source, schema) if schema else {},
	}


@frappe.whitelist(methods=["POST"])
def save_schema(source: str, fields, enforce_schema: int = 0) -> dict:
	"""Replace the metadata schema. Requires write on the Knowledge Source."""
	if isinstance(fields, str):
		try:
			fields = json.loads(fields)
		except ValueError:
			frappe.throw(_("fields must be a JSON list"))
	if not frappe.db.exists("Knowledge Source", source):
		frappe.throw(_("Knowledge Source {0} does not exist").format(source), frappe.DoesNotExistError)
	doc = frappe.get_doc("Knowledge Source", source)
	if not frappe.has_permission("Knowledge Source", "write", doc=doc):
		frappe.throw(_("Not permitted to write to Knowledge Source {0}").format(source), frappe.PermissionError)
	try:
		schema = normalize_schema(fields)
	except MetadataSchemaError as exc:
		frappe.throw(_("Invalid metadata schema: {0}").format(exc))
	doc.set("metadata_fields", [])
	for field in schema:
		doc.append(
			"metadata_fields",
			{**field, "operators": ", ".join(field["operators"]),
			 "allowed_values": "\n".join(str(v) for v in field["allowed_values"])},
		)
	doc.enforce_schema = 1 if int(enforce_schema or 0) else 0
	doc.save()
	return describe_schema(source)


@frappe.whitelist(methods=["POST"])
def set_input_metadata(knowledge_input: str, metadata) -> dict:
	"""Replace one document's metadata. Requires write on the Knowledge Input.

	Validated against the source schema (see ``Knowledge Input.validate``). The
	document is flagged for re-indexing so chunk metadata does not drift.
	"""
	if not frappe.db.exists("Knowledge Input", knowledge_input):
		frappe.throw(_("Knowledge Input {0} does not exist").format(knowledge_input), frappe.DoesNotExistError)
	doc = frappe.get_doc("Knowledge Input", knowledge_input)
	if not frappe.has_permission("Knowledge Input", "write", doc=doc):
		frappe.throw(_("Not permitted to edit {0}").format(knowledge_input), frappe.PermissionError)
	if not frappe.has_permission("Knowledge Source", "write", doc=doc.knowledge_source):
		frappe.throw(_("Not permitted to write to Knowledge Source {0}").format(doc.knowledge_source), frappe.PermissionError)
	doc.metadata_json = json.dumps(metadata) if not isinstance(metadata, str) else metadata
	doc.save()
	return {"name": doc.name, "metadata": json.loads(doc.metadata_json or "{}"), "needs_reprocess": True}
