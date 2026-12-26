# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""What a Studio page can be built from on this site, as the caller sees it: DocTypes, fields, apps and pages."""

from __future__ import annotations

from typing import Any

import frappe

from huf.ai.deskai.studio_authoring import archetypes, validator
from huf.ai.external.pages.studio import APP, PAGE, require_studio
from huf.ai.tools.doctype_guard import is_denylisted

MAX_DOCTYPES = 4
MAX_FOUND = 20
MAX_APPS = 20
MAX_OPTIONS = 12
# Framework modules: found by name with a query, left out of the default list.
CORE_MODULES = frozenset(
	"Core,Desk,Custom,Email,Website,Integrations,Automation,Printing,Workflow,Social,Geo,Contacts,Studio,Huf,Builder".split(",")
)


def inspect(query: str | None = None, doctypes: list[str] | None = None, app: str | None = None) -> dict[str, Any]:
	require_studio()
	if doctypes:
		return {"doctypes": _describe(doctypes), "apps": _apps(app)}
	return {
		"doctypes": _find(query),
		"apps": _apps(app),
		"next": "Call again with doctypes:[1-4 names] for exact fields.",
	}


def _readable() -> list[dict]:
	from frappe.permissions import get_doctypes_with_read

	names = [name for name in get_doctypes_with_read() if not is_denylisted(name, read_only=True)]
	return frappe.get_all(
		"DocType",
		filters={"name": ["in", names], "istable": 0, "issingle": 0, "is_virtual": 0},
		fields=["name", "module", "custom"],
		order_by="modified desc",
	)


def _find(query: str | None) -> list[str]:
	found = _readable()
	if not query:
		return [r["name"] for r in found if r["custom"] or r["module"] not in CORE_MODULES][:MAX_FOUND]
	words = query.casefold().split()
	hits = [r["name"] for r in found if any(word in r["name"].casefold() for word in words)]
	exact = {name for name in hits if name.casefold() == query.casefold()}
	return sorted(hits, key=lambda name: (name not in exact, -sum(w in name.casefold() for w in words), len(name)))[:MAX_FOUND]


def _refusal(name: str) -> tuple[str, str, str] | None:
	"""(code, why, what to do) when Studio cannot use this DocType for the caller."""
	if not frappe.db.exists("DocType", name):
		return "unknown_doctype", f"{name!r} is not a DocType on this site.", "Use one of allowed, or search with query."
	if is_denylisted(name, read_only=True):
		return "sensitive_doctype", f"{name} holds accounts, permissions or secrets.", "Show another DocType."
	if not frappe.has_permission(name, "read"):
		return "not_permitted", f"The user of this key may not read {name}.", "Ask an administrator for a role that reads it."
	meta = frappe.get_meta(name)
	if getattr(meta, "istable", 0) or getattr(meta, "issingle", 0):
		return "unsupported_doctype", f"{name} is a child table or settings DocType, not a list.", "Use the DocType that holds it."
	return None


def _describe(names: list[str]) -> list[dict[str, Any]]:
	"""Fields of each DocType; one that cannot be used says why beside the others."""
	out, readable = [], None
	for name in names[:MAX_DOCTYPES]:
		refused = _refusal(name)
		if refused is None:
			out.append(_one(name))
			continue
		error = dict(zip(("code", "message", "fix"), refused, strict=True))
		if refused[0] == "unknown_doctype":
			readable = readable if readable is not None else [r["name"] for r in _readable()]
			error["allowed"] = archetypes.difflib.get_close_matches(name, readable, n=5, cutoff=0.5) or readable[:MAX_FOUND]
		out.append({"doctype": name, "error": error})
	return out


def _one(name: str) -> dict[str, Any]:
	meta = {f.fieldname: f for f in frappe.get_meta(name).fields}
	fields = {}
	for fieldname, info in archetypes.frappe_fields(name).items():
		fields[fieldname] = _line(fieldname, info, meta.get(fieldname))
	return {
		"doctype": name,
		"title_field": frappe.get_meta(name).title_field or None,
		"fields": fields,
		"can": [p for p in ("create", "write") if frappe.has_permission(name, p)],
		"records": len(frappe.get_list(name, fields=["name"], limit_page_length=100)),
	}


def _line(fieldname: str, info: dict[str, Any], field: Any) -> str:
	"""One field in one short line: ``Select [Open|Closed] required "Status"``."""
	text = info["fieldtype"]
	options = info.get("options") or ""
	if info["fieldtype"] == "Select":
		values = [o.strip() for o in options.split("\n") if o.strip()]
		text += f" [{'|'.join(values[:MAX_OPTIONS])}{'|...' if len(values) > MAX_OPTIONS else ''}]"
	elif info["fieldtype"] == "Link":
		text += f" -> {options}"
	if getattr(field, "reqd", 0):
		text += " required"
	if info.get("read_only"):
		text += " read-only"
	label = str(info.get("label") or "")
	return text if label.casefold() == fieldname.replace("_", " ") else f'{text} "{label}"'


def _apps(only: str | None) -> list[dict[str, Any]]:
	filters = {"name": only} if only else {}
	apps = frappe.get_list(
		APP, filters=filters, fields=["name", "app_title", "route", "is_standard", "owner"],
		order_by="modified desc", limit_page_length=MAX_APPS,
	)
	pages = frappe.get_list(
		PAGE, filters={"studio_app": ["in", [a["name"] for a in apps] or [""]]},
		fields=["name", "studio_app", "page_title", "route", "published"], order_by="creation asc", limit_page_length=200,
	)
	return [
		{
			"app": a["name"],
			"title": a["app_title"],
			**({"file_backed": True} if a["is_standard"] else {}),
			"mine": a["owner"] == frappe.session.user,
			"pages": [
				{"page": p["name"], "route": p["route"], "title": p["page_title"], "published": bool(p["published"])}
				for p in pages if p["studio_app"] == a["name"]
			],
		}
		for a in apps
	]
