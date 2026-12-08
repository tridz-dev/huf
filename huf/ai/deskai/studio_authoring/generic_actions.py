"""Generic typed Studio actions: plan validation, server-side spec storage and one executor.

The approved spec is stored server side with the draft. The client names an app and an action ID
plus a record name and (for create_doc) values; it never supplies a DocType, field, target value
or method.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._util import _id, _list, _object, _text
from huf.ai.tools.doctype_guard import is_denylisted

GENERIC_KINDS = {"create_doc", "set_field", "transition"}
ROW_KINDS = {"set_field", "transition"}
PRESET_IDS = {"issue_book", "return_book"}
_KEY = "huf_studio_action:{app}:{action}"
_OPTIONAL = {"field", "value", "to", "from", "defaults", "label"}
_SCALARS = (str, int, float)


def normalize(row: dict[str, Any], doctype: str, available: dict[str, Any], permitted: set[str], typed_value) -> dict[str, Any]:
	"""Validate one generic action row against DocType meta; return the normalized spec."""
	kind = row["kind"]
	if row["id"] in PRESET_IDS or is_denylisted(doctype):
		raise ContractError("Action ID or DocType is not allowed for a generic action")

	def writable(name: Any) -> Any:
		field = available.get(name) if isinstance(name, str) else None
		if field is None or name not in permitted or getattr(field, "read_only", 0) or name in {"docstatus", "name", "owner"}:
			raise ContractError(f"Field {name!r} is unavailable or not writable on {doctype}")
		return field

	out: dict[str, Any] = {"id": _id(row["id"]), "kind": kind, "doctype": doctype, "label": _text(row.get("label") or _label(kind), 40)}
	if kind == "create_doc":
		if set(row) & {"field", "value", "to", "from"}:
			raise ContractError("create_doc takes fields and defaults only")
		fields = _list(row.get("fields"), 1, 20, "create_doc fields")
		if len(set(fields)) != len(fields):
			raise ContractError("Fields must not repeat")
		for name in fields:
			writable(name)
		defaults = row.get("defaults") or {}
		if not isinstance(defaults, dict) or len(defaults) > 20:
			raise ContractError("defaults must be an object of field values")
		for name, value in defaults.items():
			if name in fields or not typed_value(writable(name), "=", value):
				raise ContractError(f"Default for {name!r} is not a valid value")
		return {**out, "fields": list(fields), "defaults": dict(defaults)}
	if set(row) & {"fields", "defaults"}:
		raise ContractError(f"{kind} takes a single field, not fields or defaults")
	field = writable(row.get("field"))
	out["field"] = row["field"]
	if kind == "set_field":
		if set(row) & {"to", "from"} or "value" not in row or not typed_value(field, "=", row["value"]) or not _in_options(field, row["value"]):
			raise ContractError("set_field needs a field and a valid value")
		return {**out, "value": row["value"]}
	if field.fieldtype != "Select" or set(row) & {"value"} or not isinstance(row.get("to"), str) or not _in_options(field, row["to"]):
		raise ContractError("transition needs a Select field and a target that is one of its options")
	sources = _list(row.get("from", []), 0, 10, "transition from")
	if any(not isinstance(s, str) or not _in_options(field, s) for s in sources):
		raise ContractError("transition from values must be options of the field")
	return {**out, "to": row["to"], "from": list(sources)}


def _label(kind: str) -> str:
	return {"create_doc": "Add record", "set_field": "Update", "transition": "Update"}[kind]


def _in_options(field: Any, value: Any) -> bool:
	if field.fieldtype != "Select":
		return True
	return value in [o.strip() for o in (field.options or "").split("\n") if o.strip()]


def field_defs(doctype: str, names: list[str]) -> list[dict[str, Any]]:
	"""Display metadata for the form; the server never trusts it."""
	meta = frappe.get_meta(doctype)
	defs = []
	for name in names:
		f = meta.get_field(name)
		defs.append({"fieldname": name, "label": f.label or name, "fieldtype": f.fieldtype, "options": f.options if f.fieldtype == "Select" else "", "reqd": int(f.reqd or 0)})
	return defs


def store_specs(app: str, actions: list[dict[str, Any]]) -> None:
	"""Persist the approved specs alongside the draft (inside the approval transaction)."""
	for action in actions:
		if action["kind"] in GENERIC_KINDS:
			frappe.db.set_default(_KEY.format(app=app, action=action["id"]), json.dumps(action, sort_keys=True))


def _load(app: Any, action: Any) -> dict[str, Any]:
	raw = frappe.db.get_default(_KEY.format(app=app, action=action)) if isinstance(app, str) and isinstance(action, str) else None
	if not raw:
		frappe.throw("This action is not part of an approved plan", frappe.PermissionError)
	return json.loads(raw)


@frappe.whitelist(methods=["POST"])
def run_action(app: str, action: str, name: str | None = None, values: Any = None):
	spec = _load(app, action)
	doctype = spec["doctype"]
	if is_denylisted(doctype):
		frappe.throw("This DocType is not available to Studio actions", frappe.PermissionError)
	if isinstance(values, str):
		values = json.loads(values)
	values = values or {}
	if not isinstance(values, dict):
		frappe.throw("Values must be an object", frappe.ValidationError)
	if spec["kind"] == "create_doc":
		extra = set(values) - set(spec["fields"])
		if extra:
			frappe.throw(f"Field {sorted(extra)[0]!r} is not part of the approved action", frappe.PermissionError)
		frappe.has_permission(doctype, "create", throw=True)
		doc = frappe.get_doc({"doctype": doctype, **spec["defaults"], **values})
		doc.check_permission("create")
		doc.insert()
		return {"name": doc.name}
	if values or not isinstance(name, str) or not name:
		frappe.throw("Choose a record; this action takes no values", frappe.ValidationError)
	doc = frappe.get_doc(doctype, name, for_update=True)
	doc.check_permission("write")
	field = spec["field"]
	if spec["kind"] == "transition":
		if spec["from"] and doc.get(field) not in spec["from"]:
			frappe.throw(f"This record cannot move from {doc.get(field)}", frappe.ValidationError)
		doc.set(field, spec["to"])
	else:
		doc.set(field, spec["value"])
	doc.save()
	return {"name": doc.name, field: doc.get(field)}
