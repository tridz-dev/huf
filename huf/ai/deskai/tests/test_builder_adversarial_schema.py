"""DocTypes, filters and errors of the in-memory site used by the adversarial Builder suites."""

# ruff: noqa: S101, TRY003

from __future__ import annotations

import re
from types import SimpleNamespace


class Perm(Exception):
	pass


class Missing(Exception):
	pass


class Invalid(Exception):
	pass


class Duplicate(Invalid):
	pass


class Stale(Invalid):
	pass


class D(dict):
	"""frappe._dict: missing keys read as None."""

	__getattr__ = dict.get
	__setattr__ = dict.__setitem__

	def copy(self):
		return D(self)


def field(name, fieldtype="Data", permlevel=0, **kw):
	return D(
		fieldname=name,
		fieldtype=fieldtype,
		label=name.replace("_", " ").title(),
		permlevel=permlevel,
		hidden=0,
		**kw,
	)


SCHEMA = {
	"Book": [
		field("title", reqd=1),
		field("author"),
		field("summary", "Text Editor"),
		field("blurb", "Small Text"),
		field("image", "Attach Image"),
		field("published", "Check"),
		field("price", "Currency"),
		field("route"),
		field("cost_price", "Currency", permlevel=1),
		field("api_secret", "Password"),
	],
	"User": [field("email"), field("full_name"), field("enabled", "Check"), field("api_key"), field("reset_password_key")],
	"File": [field("file_name"), field("file_url"), field("is_private", "Check")],
	"Error Log": [field("method"), field("error", "Code")],
	"Communication": [field("subject"), field("content", "Text Editor")],
	"OAuth Bearer Token": [field("access_token"), field("user")],
	"Site Secret Settings": [field("title"), field("published", "Check")],
	"Salary Slip": [field("employee_name"), field("net_pay", "Currency"), field("published", "Check")],
	"Hidden Ledger": [field("title"), field("published", "Check")],
	"Web Form": [field("title"), field("route"), field("published", "Check"), field("login_required", "Check")],
	"Web Page": [field("title"), field("route"), field("published", "Check")],
	"Builder Page": [
		field("page_name"), field("page_title"), field("route"), field("published", "Check"),
		field("dynamic_route", "Check"), field("is_template", "Check"), field("is_standard", "Check"),
		field("blocks", "JSON"), field("draft_blocks", "JSON"), field("page_data_script", "Code"),
		field("meta_description"), field("meta_image"), field("canonical_url"), field("favicon"),
		field("authenticated_access", "Check"), field("disable_indexing", "Check"), field("head_html", "Code"),
		field("body_html", "Code"), field("project_folder"), field("preview"), field("client_scripts", "Table MultiSelect"),
	],
	"Huf Studio Action Spec": [field("app"), field("action"), field("spec", "Long Text")],
	"Builder Client Script": [field("script", "Code"), field("script_type")],
	"Builder Settings": [field("home_page")],
	"Website Settings": [field("home_page")],
}  # fmt: skip
SINGLES = {"Builder Settings", "Website Settings", "Site Secret Settings"}


def _cmp(value, op, target):
	op = op.lower()
	if op == "in":
		return value in target
	if op == "not in":
		return value not in target
	if op in ("like", "not like"):
		pattern = re.escape(str(target)).replace("%", ".*")
		hit = re.fullmatch(pattern, str(value or ""), re.I | re.S) is not None
		return hit if op == "like" else not hit
	if op == "is":
		return bool(value) == (target == "set")
	if op == "between":
		return target[0] <= value <= target[1]
	table = {"=": value == target, "!=": value != target}
	if op in table:
		return table[op]
	if value is None:
		return False
	return {"<": value < target, ">": value > target, "<=": value <= target, ">=": value >= target}[op]


def match(row, filters):
	if not filters:
		return True
	if isinstance(filters, str):
		return row.get("name") == filters
	if isinstance(filters, dict):
		filters = [[k, *(v if isinstance(v, (list, tuple)) else ("=", v))] for k, v in filters.items()]
	return all(_cmp(row.get(f[-3]), f[-2], f[-1]) for f in filters)


def site_meta(doctype):
	if doctype not in SCHEMA:
		raise Missing(f"DocType {doctype} not found")
	fields = SCHEMA[doctype]
	by_name = {f.fieldname: f for f in fields}
	meta = SimpleNamespace(
		name=doctype, fields=fields, issingle=int(doctype in SINGLES), istable=0, is_virtual=0, module="Test",
		title_field=None, image_field=None, custom=0, autoname=None, search_fields=None, permissions=[],
	)  # fmt: skip
	meta.get_field = by_name.get
	meta.has_field = lambda n: n in by_name
	meta.get = lambda key, default=None: getattr(meta, key, default)
	meta.get_valid_columns = lambda: ["name", "owner", "creation", "modified", "docstatus", *by_name]
	meta.get_title_field = lambda: "title" if "title" in by_name else "name"
	meta.get_label = lambda n: by_name[n].label if n in by_name else n
	meta.get_permlevel_access = lambda ptype="read", *a, **k: [0]
	meta.get_permitted_fieldnames = lambda *a, **k: [
		"name", "owner", "creation", "modified", *(f.fieldname for f in fields if not f.permlevel)
	]  # fmt: skip
	return meta


def test_filters_behave_like_the_database():
	row = {"published": 1, "title": "Alpha"}
	assert match(row, {"published": 1}) and match(row, [["Book", "title", "like", "Al%"]])
	assert not match(row, {"published": ["!=", 1]})
