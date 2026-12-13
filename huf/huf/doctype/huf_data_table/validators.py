import re
from functools import cached_property

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.model.base_document import get_controller
from frappe.model.document import Document

ALLOWED_FIELD_TYPES = {
	"Data",
	"Small Text",
	"Text",
	"Long Text",
	"Int",
	"Float",
	"Currency",
	"Percent",
	"Check",
	"Date",
	"Datetime",
	"Time",
	"Duration",
	"Select",
	"Link",
	"Rating",
	"Color",
	"Phone",
	"Attach",
	"Attach Image",
	"Tab Break",
	"Section Break",
	"Column Break",
}

LAYOUT_FIELD_TYPES = {"Tab Break", "Section Break", "Column Break"}

RESERVED_FIELDNAMES = {
	"name",
	"doctype",
	"owner",
	"creation",
	"modified",
	"modified_by",
	"docstatus",
	"idx",
	"parent",
	"parentfield",
	"parenttype",
}

# Mirrors of what Frappe's DocType controller rejects or strips from a fieldname.
_FRAPPE_RESTRICTED_FIELDNAMES = {"file_list", "flags", "autoname"}
_FRAPPE_STRIPPED_CHARS = re.compile("""['",./%@()<>{}]""")


def _reserved_keywords() -> frozenset:
	"""Frappe's reserved keywords (location differs between Frappe versions)."""
	from frappe.model import base_document

	return getattr(base_document, "RESERVED_KEYWORDS", None) or getattr(Document, "_reserved_keywords", frozenset())


def normalize_fieldname(fieldname: str) -> str:
	"""The name Frappe actually stores (``DocType.scrub_field_names``): stripped, then lowercased."""
	return _FRAPPE_STRIPPED_CHARS.sub("", fieldname).lower()


def get_fieldname_clash(fieldname: str, fieldtype: str, doctype_name: str | None = None) -> bool:
	"""Whether Frappe would reject this fieldname when the DocType is saved.

	Mirrors ``DocType.validate_field_name_conflicts``, which only runs once the
	DocType exists, so a new table would otherwise be created and then be
	impossible to save again.
	"""
	if fieldtype in LAYOUT_FIELD_TYPES or fieldtype in no_value_fields:
		return False

	fieldname = normalize_fieldname(fieldname)
	if fieldname in _reserved_keywords() or fieldname in _FRAPPE_RESTRICTED_FIELDNAMES:
		return True

	controller = Document
	if doctype_name:
		try:
			controller = get_controller(doctype_name)
		except ImportError:
			pass

	if fieldname not in dir(controller):
		return False
	member = getattr(controller, fieldname, None)
	return isinstance(member, property | cached_property) or callable(member)


def drop_removed_field_references(dt, registry, fieldnames: set[str]) -> None:
	"""Unset DocType settings that point at a field being removed, so the save can succeed."""
	if dt.title_field and dt.title_field not in fieldnames:
		dt.title_field = ""
		registry.title_field_name = ""

	# Naming by a removed field only needs a fallback when that field had to go
	# because its name clashes; otherwise leave naming as it is.
	autoname = dt.autoname or ""
	if autoname.startswith("field:"):
		source = autoname.removeprefix("field:")
		if source not in fieldnames and get_fieldname_clash(source, "Data", dt.name):
			dt.autoname = "hash"
			dt.naming_rule = "Random"
			registry.autoname_method = "Hash"


def validate_and_prepare_fields(fields: list[dict], doctype_name: str | None = None) -> list[dict]:
	"""Validate field definitions and prepare for DocType creation."""
	validated = []
	fieldnames_seen = set()

	for i, field in enumerate(fields):
		fieldtype = field.get("fieldtype")
		if fieldtype not in ALLOWED_FIELD_TYPES:
			frappe.throw(f"Field type '{fieldtype}' is not allowed")

		label = field.get("label", "")
		if not label and fieldtype not in LAYOUT_FIELD_TYPES:
			frappe.throw(f"Field at position {i + 1} must have a label")

		fieldname = normalize_fieldname(field.get("fieldname") or frappe.scrub(label or f"field_{i}"))

		if fieldname in RESERVED_FIELDNAMES:
			frappe.throw(f"Field name '{fieldname}' is reserved and cannot be used")

		if get_fieldname_clash(fieldname, fieldtype, doctype_name):
			frappe.throw(
				_(
					"Field name '{0}' is used internally by the system and cannot be used. "
					"Remove this field or use another name, such as '{0}_field'."
				).format(fieldname)
			)

		if fieldname in fieldnames_seen:
			frappe.throw(f"Duplicate field name: {fieldname}")
		fieldnames_seen.add(fieldname)

		validated_field = {
			"fieldname": fieldname,
			"fieldtype": fieldtype,
			"label": label or fieldname.replace("_", " ").title(),
			"idx": i + 1,
		}

		if fieldtype not in LAYOUT_FIELD_TYPES:
			for prop in (
				"reqd",
				"unique",
				"read_only",
				"hidden",
				"default",
				"description",
				"in_list_view",
				"non_negative",
			):
				if field.get(prop) is not None:
					validated_field[prop] = field[prop]

		if fieldtype == "Select" and field.get("options"):
			validated_field["options"] = field["options"]
		elif fieldtype == "Link" and field.get("options"):
			target = field["options"]
			if not frappe.db.exists("Huf Data Table", {"doctype_name": target}):
				frappe.throw(f"Link target '{target}' must be a Huf data table")
			validated_field["options"] = target

		if fieldtype in LAYOUT_FIELD_TYPES and field.get("label"):
			validated_field["label"] = field["label"]

		validated.append(validated_field)

	return validated


def resolve_autoname(autoname_method: str, title_field: str = "") -> str:
	"""Convert user-facing naming method to Frappe autoname string."""
	if autoname_method == "By Field" and title_field:
		return f"field:{title_field}"
	elif autoname_method == "Hash":
		return "hash"
	else:
		return "autoincrement"


def get_search_fields(fields: list[dict]) -> str:
	"""Extract first few data fields as search fields."""
	search = []
	for field in fields:
		if field["fieldtype"] not in LAYOUT_FIELD_TYPES and field["fieldtype"] in (
			"Data",
			"Small Text",
			"Text",
			"Long Text",
			"Phone",
		):
			search.append(field["fieldname"])
			if len(search) >= 3:
				break
	return ",".join(search)
