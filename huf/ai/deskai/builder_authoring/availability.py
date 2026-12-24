"""Whether Builder is installed here, and what this version of it can do. Capabilities, never version numbers."""

from __future__ import annotations

from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.errors import BuilderError

PAGE = "Builder Page"
SETTINGS = "Builder Settings"
NEEDED_FIELDS = frozenset(
	{"page_title", "route", "blocks", "draft_blocks", "page_data_script", "published", "meta_description"}
)


def installed() -> bool:
	return "builder" in (frappe.get_installed_apps() or []) and bool(frappe.db.exists("DocType", PAGE))


def require_builder() -> None:
	if not installed():
		raise BuilderError("builder_missing", "Frappe Builder is not installed on this site.")
	missing = sorted(field for field in NEEDED_FIELDS if not frappe.get_meta(PAGE).has_field(field))
	if missing:
		raise BuilderError(
			"builder_unsupported", f"This Frappe Builder version has no {', '.join(missing)} field.", "Update Builder."
		)


def require_permission(ptype: str, doc: Any = None) -> None:
	"""The calling user's own Builder Page permission. Nothing here ever ignores permissions."""
	if not frappe.session.user or frappe.session.user == "Guest":
		raise BuilderError("not_permitted", "Sign in first.")
	if not frappe.has_permission(PAGE, ptype, doc=doc):
		raise BuilderError(
			"not_permitted",
			f"{frappe.session.user} has no {ptype} permission on Builder Page.",
			"The Website Manager role gives it.",
		)


def builder_path() -> str:
	return str(frappe.conf.get("builder_path") or "builder").strip("/")


def lint_available() -> bool:
	try:
		frappe.get_attr("builder.lint.lint_page")
	except Exception:  # noqa: BLE001 - absent on released versions of Builder
		return False
	return True
