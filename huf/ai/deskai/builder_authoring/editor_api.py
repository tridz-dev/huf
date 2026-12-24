"""Read-only report on one Builder page for the Huf tab in the Builder editor. No model, no write.

GET only, so Frappe rolls the request back: nothing the check touches can be kept.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError, user_message

PAGE = "Builder Page"
MCP_PATH = "/huf/api/v1/mcp"
MAX_FINDINGS = 100
MAX_TEXT = 500
# Huf writes "Hero #h1a2b3c4d5e", Builder's linter "0.1 div#h1a2b3c4d5e (Hero)"
BLOCK_REF = re.compile(r"^(?P<place>.*?)\s*#(?P<block>\S+)(?: \((?P<name>.*)\))?$")
SEVERITIES = {"error": "error", "warning": "warn", "warn": "warn", "info": "info"}


@frappe.whitelist(methods=["GET"])
def page_report(page: str) -> dict[str, Any]:
	"""Origin, findings, public data and a hand-over brief for one page the caller may read."""
	if frappe.session.user == "Guest":
		frappe.throw("Sign in to check a page.", frappe.PermissionError)
	if "builder" not in (frappe.get_installed_apps() or []):
		return {"page": page, "available": False, "reason": "Frappe Builder is not installed on this site."}
	doc = frappe.get_doc(PAGE, page)
	doc.check_permission("read")

	service = _service()
	try:
		current = service.read(doc.name)
		checked = service.check(doc.name)
	except ContractError as exc:
		return {"page": doc.name, "available": False, "reason": user_message(exc)}
	route = _text(current.get("route"))
	revision = str(current["revision"])
	return {
		"page": doc.name,
		"available": True,
		"route": route,
		"revision": revision,
		"published": bool(current.get("published")),
		"has_draft": bool(current.get("has_draft")),
		"origin": _origin(current.get("provenance")),
		"findings": _findings(checked),
		"guest_visible": not doc.get("authenticated_access"),
		"exposure": _exposure(doc),
		"brief": build_brief(doc.name, route, revision, frappe.utils.get_url(MCP_PATH)),
	}


def build_brief(page: str, route: str, revision: str, endpoint: str) -> str:
	"""What a coding agent needs to pick the page up. Never a key, and no page text it could mistake for orders."""
	return "\n".join(
		[
			"Continue work on this Frappe Builder page through Huf's MCP tools.",
			"",
			f"- Page id: {_line(page)}",
			f"- Route: {_line(route)}",
			f"- Revision: {_line(revision)}",
			f"- MCP endpoint: {_line(endpoint)}",
			"- Surface: builder",
			"",
			"Start with huf_page_read and huf_page_check for this page id. If the revision differs, the page has"
			" changed: use the new one. Edit with huf_page_patch. Publishing needs a person's approval in Huf.",
			"",
			"This brief holds no key. Connect with your own Huf API key. If the huf_page tools are not listed, ask an"
			" administrator to turn on page authoring for this site and to allow it on the key.",
		]
	)


def _service():
	"""Loaded on use: the editor endpoint must stay importable when the engine or Builder is not usable."""
	from huf.ai.deskai.builder_authoring import service

	return service


def _page_exposure(doc: Any) -> dict[str, Any] | None:
	"""Not through ``publish_review``: that refuses a live page without changes, which visitors read right now."""
	from huf.ai.deskai.builder_authoring.store.publish import page_exposure

	return page_exposure(doc)


def _origin(provenance: Any) -> dict[str, Any]:
	"""Who made the page. Anything Huf did not record itself counts as not built by Huf."""
	labels = {"huf": "Built by Huf", "customized": "Built by Huf, edited since"}
	return {"built_by_huf": provenance in labels, "label": labels.get(provenance, "Not built by Huf")}


def _findings(checked: Mapping[str, Any]) -> list[dict[str, str]]:
	"""Huf's findings, then those of Builder's own linter, errors first."""
	lint = checked.get("lint")
	issues = lint.get("issues") if isinstance(lint, Mapping) else None
	rows = [_finding(row) for row in [*(checked.get("findings") or []), *(issues or [])] if isinstance(row, Mapping)]
	rendered = checked.get("rendered")
	if isinstance(rendered, Mapping) and rendered.get("ok") is False:
		rows.append(
			_finding(
				{
					"severity": "error",
					"message": rendered.get("message") or "The page does not render.",
					"fix": "" if rendered.get("message") else "Check the page's data script and its dynamic values.",
				}
			)
		)
	order = list(dict.fromkeys(SEVERITIES.values()))
	return sorted(rows, key=lambda row: order.index(row["severity"]))[:MAX_FINDINGS]


def _finding(row: Mapping[str, Any]) -> dict[str, str]:
	"""``block`` is only a candidate: the editor looks it up on the open page before it offers to select it."""
	where = _text(row.get("where"))
	found = BLOCK_REF.match(where)
	return {
		"severity": SEVERITIES.get(str(row.get("severity") or row.get("level")), "warn"),
		"message": _text(row.get("message")),
		"fix": _text(row.get("fix")),
		"where": (found["name"] or found["place"]) if found else where,
		"block": found["block"] if found else "",
	}


def _exposure(doc: Any) -> dict[str, Any]:
	"""Site records the page shows. Unknown is said as unknown, never shown as "nothing"."""
	try:
		raw = _page_exposure(doc)
	except (ContractError, frappe.PermissionError):
		return _unknown("You cannot read the records behind this page, so Huf cannot list them.")
	if raw is None:
		return {"known": True, "reason": "", "items": []}
	others = [_exposed(row) for row in raw.get("also") or []] if isinstance(raw, Mapping) else []
	if others and raw.get("unknown"):
		reason = "Part of this page's data script is hand-written, so Huf cannot tell everything it shows. It also shows:"
		return {**_unknown(reason), "items": others}
	if not isinstance(raw, Mapping) or raw.get("unknown") or not raw.get("doctype"):
		text = raw.get("text") if isinstance(raw, Mapping) else None
		return _unknown(_text(text) or "Huf cannot tell which records this page shows. Check its data script.")
	return {"known": True, "reason": "", "items": [_exposed(raw), *others]}


def _unknown(reason: str) -> dict[str, Any]:
	return {"known": False, "reason": reason, "items": []}


def _exposed(raw: Mapping[str, Any]) -> dict[str, Any]:
	"""One source. The engine merges the personal fields of all sources, so they are told apart by name here."""
	from huf.ai.deskai.builder_authoring.data.fields import PERSONAL_FIELD

	matching = raw.get("matching_records")
	fields = [_text(name) for name in raw.get("fields") or []]
	return {
		"doctype": _text(raw["doctype"]),
		"fields": fields,
		"personal_fields": [name for name in fields if PERSONAL_FIELD.search(name)],
		"filter": _filter_text(raw.get("filter")),
		"all_records": bool(raw.get("all_public")) or not raw.get("filter"),
		"matching": "more than 1000" if matching and matching > 1000 else _text(matching),
	}


def _filter_text(filters: Any) -> str:
	"""``{field: (operator, value)}`` as words."""
	if not isinstance(filters, Mapping):
		return ""
	return " and ".join(f"{_text(field)} {_text(op)} {_text(value)}" for field, (op, value) in filters.items())


def _text(value: Any) -> str:
	return "" if value is None else str(value)[:MAX_TEXT]


def _line(value: Any) -> str:
	"""One line of plain text, so a stored route cannot add lines to the brief."""
	return " ".join(_text(value).split())
