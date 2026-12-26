# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``DataTable`` config kind: a custom record type (a ``Huf Data Table`` and its generated ``HF <name>`` DocType) as code.

``metadata.name`` is the table name. ``spec.fields`` is the complete field list in the shape ``create_data_table`` takes
(``fieldname``, ``label``, ``fieldtype``, ``options``, ``reqd``, ``unique``, ``default``, ``in_list_view`` ...); it goes through
the same validator as the dashboard (reserved names, allowed types, link targets), reported at plan time as ``issues``.

Adding or changing a field is an ``update``. A change that can lose data is **destructive** and plan-only: removing a field
(its column and values go) and changing a field's type are refused with ``data_table.destructive`` unless the manifest says
``allow_destructive: true``, in which case the plan still lists them as warnings. ``autoname_method`` and ``title_field``
are fixed when the table is created; a different value on an existing table is an error. Pruning deletes a table only while it
holds no records.

The write goes through ``huf_data_table.api`` after the ``data.tables.manage`` gate, so the Channel Builder Service preset can
apply tables without System Manager.
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import differ, gates
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.errors import RefusedError
from huf.api.v1.config.schemas import FieldSpec
from huf.api.v1.errors import ValidationError

STR, BOOL = FieldSpec("str"), FieldSpec("bool")
DOCTYPE = "Huf Data Table"
_CAPS = {"*": "data.tables.manage"}
_FIELD_KEYS = {"fieldname", "label", "fieldtype", "options", "reqd", "unique", "read_only", "hidden", "default", "description", "in_list_view", "non_negative"}
_COMPARED = ("fieldtype", "label", "options", "reqd", "unique", "read_only", "hidden", "default", "description", "in_list_view", "non_negative")


def _same(value) -> str:
	"""Unset, 0, false and "" are the same: Frappe stores the default of a flag as 0, a manifest leaves it out."""
	if value in (None, "", 0, False):
		return ""
	return str(int(value)) if isinstance(value, (bool, int)) else str(value)


def _projection(field: dict, keys=_COMPARED) -> dict:
	return {k: _same(field.get(k)) for k in _COMPARED if k in keys}


class DataTableApplier(Applier):
	kind = "DataTable"
	doctype = DOCTYPE
	commits = True  # creating or altering the generated table is DDL, which MariaDB commits
	scalars = {
		"description": STR, "table_group": STR, "icon": STR,
		"autoname_method": FieldSpec("str", ("Autoincrement", "Hash", "By Field")),
		"title_field": STR, "allow_destructive": BOOL,
	}

	# --- identity and permission --------------------------------------------

	def locate(self, name):
		return frappe.db.get_value(DOCTYPE, {"table_name": name}, "name")

	def check_permission(self, action, manifest=None, doc=None):
		return gates.allowed(DOCTYPE, action, _CAPS, doc)

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return super().allowed_keys() | {"fields"}

	def extra_schema_properties(self):
		return {
			"fields": {
				"type": "array", "description": "The complete field list. Removing a field or changing its type is destructive and needs allow_destructive.",
				"items": {
					"type": "object", "additionalProperties": False,
					"properties": {k: {"type": ["string", "integer", "boolean", "number"]} for k in sorted(_FIELD_KEYS)},
					"required": ["fieldtype"],
				},
			}
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		rows = spec.get("fields")
		if not isinstance(rows, list) or not rows:
			raise ValidationError(f"{label}: spec.fields is required and must list at least one field.")
		for i, row in enumerate(rows):
			if not isinstance(row, dict):
				raise ValidationError(f"{label}: spec.fields[{i}] must be an object.")
			unknown = set(row) - _FIELD_KEYS
			if unknown:
				raise ValidationError(f"{label}: unknown field spec.fields[{i}].{sorted(unknown)[0]}.")

	# --- desired state -----------------------------------------------------------

	def _wanted(self, manifest, doctype_name: str | None) -> list[dict]:
		from huf.huf.doctype.huf_data_table.validators import validate_and_prepare_fields

		return validate_and_prepare_fields(manifest.spec["fields"], doctype_name)

	def _live_fields(self, doctype_name: str) -> list[dict]:
		return [
			{k: f.get(k) for k in ("fieldname", *_COMPARED)}
			for f in frappe.get_meta(doctype_name).fields
			if f.fieldtype not in ("Tab Break", "Section Break", "Column Break")
		]

	def _delta(self, manifest, live_registry) -> dict:
		"""Fields added, changed, removed and the type changes among them, against the generated DocType."""
		doctype_name = live_registry.doctype_name
		validated = self._wanted(manifest, doctype_name)
		# only what the manifest sets is compared: Frappe fills the rest itself (for example in_list_view on the first field)
		listed = {f["fieldname"]: {"fieldtype", "label", *(k for k in _COMPARED if k in row)} for f, row in zip(validated, manifest.spec["fields"], strict=True)}
		wanted = {f["fieldname"]: f for f in validated if f["fieldtype"] not in ("Tab Break", "Section Break", "Column Break")}
		live = {f["fieldname"]: f for f in self._live_fields(doctype_name)}
		added = [n for n in wanted if n not in live]
		removed = [n for n in live if n not in wanted]
		changed, retyped = [], []
		for name, field in wanted.items():
			if name in live and _projection(field, listed[name]) != _projection(live[name], listed[name]):
				changed.append(name)
				if _same(field.get("fieldtype")) != _same(live[name].get("fieldtype")):
					retyped.append(name)
		return {"added": added, "removed": removed, "changed": changed, "retyped": retyped}

	def issues(self, manifest, siblings=frozenset()):
		found = []
		registry = self.locate(manifest.name)
		live = frappe.get_doc(DOCTYPE, registry) if registry else None
		try:
			self._wanted(manifest, live.doctype_name if live else None)
		except frappe.ValidationError as exc:
			return [{"path": "/spec/fields", "code": "data_table.invalid", "severity": "error",
				"message": f"{manifest.label}: {frappe.utils.strip_html(str(exc)).strip()}"}]
		if not live:
			return found
		spec = manifest.spec
		for key, live_value in (("autoname_method", live.autoname_method), ("title_field", live.title_field_name)):
			if key in spec and differ.norm(spec[key]) != differ.norm(live_value):
				found.append({"path": f"/spec/{key}", "code": "data_table.immutable", "severity": "error",
					"message": f"{manifest.label}: {key} is fixed when the table is created (now '{live_value or ''}')."})
		delta = self._delta(manifest, live)
		records = frappe.db.count(live.doctype_name)
		destructive = [(n, "remove") for n in delta["removed"]] + [(n, "retype") for n in delta["retyped"]]
		for name, kind in destructive:
			verb = "removing" if kind == "remove" else "changing the type of"
			found.append({
				"path": f"/spec/fields/{name}", "code": "data_table.destructive",
				"severity": "warning" if spec.get("allow_destructive") else "error",
				"message": f"{manifest.label}: {verb} field '{name}' can lose its data ({records} record(s) now). Set allow_destructive: true to apply it.",
			})
		return found

	# --- diff -----------------------------------------------------------------------

	def create_changes(self, manifest):
		changes = super().create_changes(manifest)
		return changes + [{"field": "fields", "from": [], "to": [f.get("fieldname") or f.get("label") for f in manifest.spec["fields"]]}]

	def desired_scalars(self, manifest):
		return {k: v for k, v in super().desired_scalars(manifest).items() if k != "allow_destructive"}

	def diff(self, live, manifest):
		scalars = {k: v for k, v in self.desired_scalars(manifest).items() if k not in ("autoname_method", "title_field")}
		changes = differ.diff_scalars(live, scalars)
		delta = self._delta(manifest, live)
		if any(delta.values()):
			changes.append({"field": "fields", "from": None, "to": None, **{k: v for k, v in delta.items() if v}})
		return changes

	# --- writes -----------------------------------------------------------------------

	def create(self, manifest):
		from huf.huf.doctype.huf_data_table import api

		spec = manifest.spec
		api.create_data_table(
			manifest.name, spec["fields"], spec.get("description", ""), spec.get("table_group", ""), spec.get("icon", ""),
			spec.get("autoname_method", "Autoincrement"), spec.get("title_field", ""),
		)
		return frappe.get_doc(DOCTYPE, self.locate(manifest.name))

	def update(self, doc, manifest):
		from huf.huf.doctype.huf_data_table import api

		spec = manifest.spec
		delta = self._delta(manifest, doc)
		destructive = delta["removed"] + delta["retyped"]
		if destructive and not spec.get("allow_destructive"):
			raise RefusedError(f"{manifest.label}: refusing to drop or retype {', '.join(destructive)} without allow_destructive.", code="data_table_destructive")
		fields = spec["fields"] if any(delta.values()) else None
		api.update_data_table(
			doc.name, fields, spec.get("description"), spec.get("table_group"), spec.get("icon"),
		)
		return frappe.get_doc(DOCTYPE, doc.name)

	def delete(self, docname):
		from huf.huf.doctype.huf_data_table import api

		doctype_name = frappe.db.get_value(DOCTYPE, docname, "doctype_name")
		records = frappe.db.count(doctype_name) if doctype_name and frappe.db.exists("DocType", doctype_name) else 0
		if records:
			raise RefusedError(f"DataTable/{docname}: the table holds {records} record(s); empty it before pruning.", code="data_table_not_empty")
		api.delete_data_table(docname)


APPLIERS = (DataTableApplier,)
