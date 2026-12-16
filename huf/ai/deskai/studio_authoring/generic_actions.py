"""Generic typed Studio actions: plan validation, server-side spec storage and one executor.

The approved spec is stored server side in the private "Huf Studio Action Spec" DocType (System Manager only,
read through the DB layer, so it never reaches boot data) and is bound to the Studio App it was approved for. The client names an app and an action ID
plus a record name and (for create_doc) values; it never supplies a DocType, field, target value
or method.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
from typing import Any

import frappe

from huf.ai.api_support import require_permission

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._util import _id, _list, _object, _text
from huf.ai.tools.doctype_guard import is_denylisted

GENERIC_KINDS = {"create_doc", "set_field", "transition"}
ROW_KINDS = {"set_field", "transition"}
PRESET_IDS = {"issue_book", "return_book"}
SPEC_DOCTYPE = "Huf Studio Action Spec"
SCALAR_FIELDTYPES = {"Data", "Small Text", "Text", "Long Text", "Int", "Float", "Currency", "Percent", "Check", "Select", "Date", "Datetime", "Time", "Link"}
_OPTIONAL = {"field", "value", "to", "from", "defaults", "label"}
_SCALARS = (str, int, float)


def normalize(row: dict[str, Any], doctype: str, available: dict[str, Any], permitted: set[str], typed_value) -> dict[str, Any]:
	"""Validate one generic action row against DocType meta; return the normalized spec."""
	kind = row["kind"]
	if row["id"] in PRESET_IDS or is_denylisted(doctype):
		raise ContractError("Action ID or DocType is not allowed for a generic action")

	def writable(name: Any) -> Any:
		field = available.get(name) if isinstance(name, str) else None
		if field is None or name not in permitted or getattr(field, "read_only", 0) or name in {"docstatus", "name", "owner"} or field.fieldtype not in SCALAR_FIELDTYPES:
			ok = sorted(n for n, f in available.items() if n in permitted and not getattr(f, "read_only", 0) and f.fieldtype in SCALAR_FIELDTYPES and n not in {"docstatus", "name", "owner"})
			raise ContractError(f"Field {name!r} is unavailable or not writable on {doctype}; writable fields: {', '.join(ok)}")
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
			if name in fields or not typed_value(writable(name), "=", value) or not _clean(value):
				raise ContractError(f"Default for {name!r} is not a valid value")
		fields = list(fields) + _missing_required(doctype, available, permitted, set(fields) | set(defaults))
		if len(fields) > 20:
			raise ContractError(f"create_doc needs too many fields once required fields are added: {', '.join(fields)}")
		return {**out, "fields": fields, "defaults": dict(defaults)}
	if set(row) & {"fields", "defaults"}:
		raise ContractError(f"{kind} takes a single field, not fields or defaults")
	field = writable(row.get("field"))
	out["field"] = row["field"]
	if kind == "set_field":
		if "to" in row or "value" not in row or not typed_value(field, "=", row["value"]) or not _in_options(field, row["value"]) or not _clean(row["value"]):
			raise ContractError("set_field needs a field and a valid value")
		sources = _list(row.get("from", []), 0, 10, "set_field from")
		if any(not isinstance(s, str) or not _clean(s) or not _in_options(field, s) for s in sources):
			raise ContractError("set_field from values must be valid values of the field")
		return {**out, "value": row["value"], "from": list(sources)}
	if field.fieldtype != "Select" or set(row) & {"value"} or not isinstance(row.get("to"), str) or not _in_options(field, row["to"]):
		raise ContractError("transition needs a Select field and a target that is one of its options")
	sources = _list(row.get("from", []), 0, 10, "transition from")
	if any(not isinstance(s, str) or not _in_options(field, s) for s in sources):
		raise ContractError("transition from values must be options of the field")
	return {**out, "to": row["to"], "from": list(sources)}


def _missing_required(doctype: str, available: dict[str, Any], permitted: set[str], given: set[str]) -> list[str]:
	"""Mandatory fields the form must collect: auto-added when scalar, refused otherwise."""
	try:
		autoname = str(getattr(frappe.get_meta(doctype), "autoname", "") or "")
	except Exception:  # noqa: BLE001
		autoname = ""
	naming = autoname[6:] if autoname.startswith("field:") else ""
	add: list[str] = []
	blocked: list[str] = []
	for name, f in available.items():
		if not getattr(f, "reqd", 0) or name in given or name == naming or getattr(f, "default", None) not in (None, ""):
			continue
		if getattr(f, "read_only", 0) or getattr(f, "fetch_from", None) or name in {"docstatus", "name", "owner"} or f.fieldtype in {"Table", "Table MultiSelect"}:
			continue
		(add if name in permitted and f.fieldtype in SCALAR_FIELDTYPES else blocked).append(name)
	if blocked:
		ok = sorted(n for n, f in available.items() if n in permitted and not getattr(f, "read_only", 0) and f.fieldtype in SCALAR_FIELDTYPES)
		raise ContractError(f"create_doc on {doctype} cannot satisfy required non-scalar or unavailable fields: {', '.join(blocked)}; writable fields: {', '.join(ok)}")
	return add


def _clean(value: Any) -> bool:
	"""Same character rule as plan text: no markup or template braces in stored values."""
	return not (isinstance(value, str) and any(c in value for c in "<>{}\x00"))


def _label_text(value: Any, fallback: str) -> str:
	text = "".join(c for c in str(value or "") if c not in "<>{}\x00\r\n").strip()[:60]
	return text or "".join(c for c in fallback if c.isalnum() or c in "_ ")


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
		options = "\n".join(_label_text(o, "") for o in (f.options or "").split("\n") if o.strip() and _clean(o)) if f.fieldtype == "Select" else ""
		defs.append({"fieldname": name, "label": _label_text(f.label, name), "fieldtype": f.fieldtype, "options": options, "reqd": int(f.reqd or 0)})
	return defs


def _spec_name(app: str, action: str) -> str:
	return hashlib.sha1(f"{app}\n{action}".encode()).hexdigest()  # noqa: S324 - key, not security


def store_specs(app: str, actions: list[dict[str, Any]]) -> None:
	"""Persist the approved specs for a Studio App (inside the approval transaction), replacing older ones."""
	revoke_specs(app)
	created = str(frappe.db.get_value("Studio App", app, "creation"))
	for action in actions:
		if action["kind"] in GENERIC_KINDS:
			frappe.get_doc({
				"doctype": SPEC_DOCTYPE, "spec_key": _spec_name(app, action["id"]), "app": app, "action": action["id"],
				"app_creation": created, "spec": json.dumps(action, sort_keys=True),
			}).insert(ignore_permissions=True)


def add_specs(app: str, actions: list[dict[str, Any]]) -> None:
	"""Add generic action specs to an app that already has some, without touching the existing ones.

	An action ID the app already stores must be identical (the new page reuses it); a different definition is
	refused so a new page can never change what an existing page's button does.
	"""
	created = str(frappe.db.get_value("Studio App", app, "creation"))
	for action in actions:
		if action["kind"] not in GENERIC_KINDS:
			continue
		key = _spec_name(app, action["id"])
		stored = frappe.db.get_value(SPEC_DOCTYPE, key, ["spec", "app_creation"], as_dict=True)
		if stored:
			if stored["app_creation"] != created or json.loads(stored["spec"]) != json.loads(json.dumps(action, sort_keys=True)):
				raise ContractError(f"Action ID {action['id']!r} is already defined differently in this app; use a new action ID")
			continue
		frappe.get_doc({
			"doctype": SPEC_DOCTYPE, "spec_key": key, "app": app, "action": action["id"],
			"app_creation": created, "spec": json.dumps(action, sort_keys=True),
		}).insert(ignore_permissions=True)


def revoke_specs(app: str) -> None:
	"""Delete every stored spec for an app (draft deleted or replaced by a new plan)."""
	for name in frappe.get_all(SPEC_DOCTYPE, filters={"app": app}, pluck="name", ignore_permissions=True):
		frappe.delete_doc(SPEC_DOCTYPE, name, ignore_permissions=True, force=True)


def on_studio_app_trash(doc: Any, method: str | None = None) -> None:
	revoke_specs(doc.name)


def _check_viewer(app: str) -> None:
	"""Mirror frappe.studio.utils.validate_app_viewer_access: Studio Page readers, or a published page."""
	if frappe.has_permission("Studio Page", ptype="read"):
		return
	if not frappe.db.exists("Studio Page", {"studio_app": app, "published": 1}):
		frappe.throw("Not permitted", frappe.PermissionError)


def _load(app: Any, action: Any) -> dict[str, Any]:
	if not (isinstance(app, str) and isinstance(action, str)):
		frappe.throw("This action is not part of an approved plan", frappe.PermissionError)
	created = frappe.db.get_value("Studio App", app, "creation")
	row = frappe.db.get_value(SPEC_DOCTYPE, _spec_name(app, action), ["spec", "app_creation"], as_dict=True)
	if not row or created is None or str(created) != row["app_creation"]:
		frappe.throw("This action is not part of an approved plan", frappe.PermissionError)
	_check_viewer(app)
	return json.loads(row["spec"])


def _check_values(doctype: str, values: dict[str, Any], spec: dict[str, Any]) -> None:
	from huf.ai.deskai.studio_authoring.validator import _typed_value

	meta = frappe.get_meta(doctype)
	for name, value in values.items():
		field = meta.get_field(name)
		if field is None or field.fieldtype not in SCALAR_FIELDTYPES or isinstance(value, (dict, list, bool)) and field.fieldtype != "Check":
			frappe.throw(f"Field {name!r} is not part of the approved action", frappe.PermissionError)
		if not _typed_value(field, "=", value) or not _clean(value) or not _in_options(field, value):
			frappe.throw(f"Value for {name!r} is not valid", frappe.ValidationError)


@frappe.whitelist(methods=["POST"])
def run_action(app: str, action: str, name: str | None = None, values: Any = None):
	spec = _load(app, action)
	doctype = spec["doctype"]
	if is_denylisted(doctype):
		frappe.throw("This DocType is not available to Studio actions", frappe.PermissionError)
	if isinstance(values, str):
		try:
			values = json.loads(values)
		except ValueError:
			frappe.throw("Values must be valid JSON", frappe.ValidationError)
	values = values or {}
	if not isinstance(values, dict):
		frappe.throw("Values must be an object", frappe.ValidationError)
	if spec["kind"] == "create_doc":
		extra = set(values) - set(spec["fields"])
		if extra:
			frappe.throw(f"Field {sorted(extra)[0]!r} is not part of the approved action", frappe.PermissionError)
		_check_values(doctype, values, spec)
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
	if spec["kind"] == "set_field" and spec.get("from") and doc.get(field) not in spec["from"]:
		frappe.throw(f"This record cannot change from {doc.get(field)}", frappe.ValidationError)
	if spec["kind"] == "transition":
		if spec["from"] and doc.get(field) not in spec["from"]:
			frappe.throw(f"This record cannot move from {doc.get(field)}", frappe.ValidationError)
		doc.set(field, spec["to"])
	else:
		doc.set(field, spec["value"])
	doc.save()
	return {"name": doc.name, field: doc.get(field)}


@frappe.whitelist(methods=["GET", "POST"])
def display_settings():
	"""Site display formats for Studio forms; read-only. Logged-in users only (never guests)."""
	require_permission(frappe.session.user != "Guest", "Log in to read display settings")
	return {"date_format": frappe.db.get_single_value("System Settings", "date_format") or "yyyy-mm-dd"}
