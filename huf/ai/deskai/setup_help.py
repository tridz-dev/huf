"""DeskAI setup help: what stops the chat assistant from answering, said as a next step with a link.

The chat panel shows these instead of framework text ("Password not found for AI Provider X api_key",
"Agent model is not configured", "DeskAI is disabled"). Only fixed sentences and Desk routes are returned; no
exception text, key value or stack ever reaches the panel. ``describe`` and ``from_error_text`` are pure.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

SETTINGS_ROUTE = "/app/huf-deskai-settings"
_ROUTE = re.compile(r"^/app/[a-z0-9][a-z0-9/_-]{0,120}$")
_NAME = re.compile(r"[^\w .@&()-]+")

_NO_KEY = re.compile(r"Password not found for AI Provider (?P<name>.+?) api_key")
_NO_MODEL = re.compile(r"Agent model is not configured|assistant has no AI model", re.I)
_DISABLED = re.compile(r"DeskAI is disabled", re.I)


def _name(value: Any) -> str:
	return _NAME.sub("", str(value or "")).strip()[:80]


def _route(base: str, name: str | None = None) -> str:
	return base + ("/" + quote(name, safe="") if name else "")


def describe(code: str, *, agent: str | None = None, provider: str | None = None, setup_route: str | None = None) -> dict[str, str] | None:
	"""The fixed help for a setup problem. ``setup_route`` (an app's own setup page, from the agent display hook) wins over
	the generic Huf record for the key and model problems."""
	agent, provider = _name(agent), _name(provider)
	own = setup_route if isinstance(setup_route, str) and _ROUTE.match(setup_route) else None
	if code == "not_ready":  # R6-6: for people who cannot fix it: no names, no settings link
		return {"code": code, "message": "The assistant is not ready yet. Ask an administrator to finish setting it up."}
	if code == "disabled":
		return {"code": code, "message": "Desk chat is not switched on for this site. An administrator can turn it on in Huf DeskAI Settings.",
			"link": SETTINGS_ROUTE, "link_label": "Open Huf DeskAI Settings"}
	if code == "no_key":
		who = f"The AI provider {provider}" if provider else "The assistant's AI provider"
		return {"code": code, "message": f"{who} has no API key saved, so the assistant cannot answer yet. An administrator can add the key.",
			"link": own or _route("/app/ai-provider", provider or None), "link_label": "Add the API key"}
	if code == "no_model":
		return {"code": code, "message": "This assistant has no AI model yet, so it cannot answer. An administrator can choose a provider and model for it.",
			"link": own or _route("/app/agent", agent or None), "link_label": "Choose a model"}
	return None


def from_error_text(text: Any, *, agent: str | None = None, setup_route: str | None = None) -> dict[str, str] | None:
	"""Help for a known setup failure message, else None (the caller shows its own generic line)."""
	text = str(text or "")
	m = _NO_KEY.search(text)
	if m:
		return describe("no_key", provider=m.group("name"), setup_route=setup_route)
	if _NO_MODEL.search(text):
		return describe("no_model", agent=agent, setup_route=setup_route)
	if _DISABLED.search(text):
		return describe("disabled")
	return None


def _can_write(doctype: str, name: str | None = None) -> bool:
	import frappe  # noqa: PLC0415

	try:
		return bool(frappe.has_permission(doctype, "write", doc=name) if name else frappe.has_permission(doctype, "write"))
	except Exception:
		return False


def for_viewer(help: dict[str, str] | None, doctype: str, name: str | None = None) -> dict[str, str] | None:
	"""R6-6: the full help (names, links) only for someone who can edit the record that needs fixing; others get a generic line."""
	if not help:
		return None
	return help if _can_write(doctype, name) else describe("not_ready")


def _has_key(provider: str) -> bool:
	"""Whether a provider has an API key saved, from the __Auth row's presence; the key is never decrypted."""
	import frappe  # noqa: PLC0415

	return bool(frappe.db.exists("__Auth", {"doctype": "AI Provider", "name": provider, "fieldname": "api_key", "encrypted": 1}))


def setup_issue(agent_name: str | None, *, setup_route: str | None = None) -> dict[str, str] | None:
	"""What keeps ``agent_name`` from answering (no model, provider without key), or None when it looks ready.
	Reads only flags; a key is never read or decrypted. Names and links go only to people who can fix the record (R6-6)."""
	if not agent_name:
		return None
	import frappe  # noqa: PLC0415

	try:
		row = frappe.db.get_value("Agent", agent_name, ["model", "provider"], as_dict=True) or {}
	except Exception:
		return None
	if not row.get("model"):
		return for_viewer(describe("no_model", agent=agent_name, setup_route=setup_route), "Agent", agent_name)
	provider = row.get("provider") or frappe.db.get_value("AI Model", row["model"], "provider")
	if not provider:
		return for_viewer(describe("no_model", agent=agent_name, setup_route=setup_route), "Agent", agent_name)
	try:
		has_key = _has_key(provider)
	except Exception:
		has_key = True  # unreadable: let the run say what is wrong rather than block a working setup
	if has_key:
		return None
	return for_viewer(describe("no_key", provider=provider, setup_route=setup_route), "AI Provider", provider)
