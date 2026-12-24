"""Titles of linked records, joined into a list so tables show names and not record IDs."""

from __future__ import annotations


def link_titles(binding: dict) -> dict[str, tuple[str, str]]:
	"""Map Link fields to (display alias, select spec) so tables show titles, not record IDs.

	Uses Frappe's `link_field.target_field as alias` select. A title is joined only when the
	compiling user can read the target DocType and title field. Viewers at runtime may lack that
	read: Frappe's db_query strips joined columns the viewer cannot read (db_query.py:766-787),
	so the alias is then absent and cells fall back to the stored ID (`alias || field`).
	"""
	result: dict[str, tuple[str, str]] = {}
	try:
		import frappe
		from frappe.model import get_permitted_fields

		meta = frappe.get_meta(binding["doctype"])
		for field in binding["fields"]:
			df = meta.get_field(field)
			target = getattr(df, "options", None) if df is not None and df.fieldtype == "Link" else None
			if not target or not frappe.has_permission(target, "read"):
				continue
			target_meta = frappe.get_meta(target)
			readable = set(get_permitted_fields(target))
			candidates = [
				target_meta.get("title_field"),
				*[f.strip() for f in (target_meta.get("search_fields") or "").split(",")],
				"title",
				"full_name",
			]
			title = next((f for f in candidates if f and f != "name" and target_meta.has_field(f) and f in readable), None)
			alias = f"{field}_{title}" if title else ""
			if title and alias not in binding["fields"]:
				result[field] = (alias, f"{field}.{title} as {alias}")
	except Exception:  # noqa: BLE001 - no site/meta available: fall back to plain IDs
		return {}
	return result
