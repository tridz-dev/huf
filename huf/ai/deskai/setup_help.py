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


def setup_issue(agent_name: str | None, *, setup_route: str | None = None) -> dict[str, str] | None:
	"""What keeps ``agent_name`` from answering (no model, provider without key), or None when it looks ready.
	Reads only flags; a key value is never read into the result."""
	if not agent_name:
		return None
	import frappe  # noqa: PLC0415

	try:
		row = frappe.db.get_value("Agent", agent_name, ["model", "provider"], as_dict=True) or {}
	except Exception:
		return None
	if not row.get("model"):
		return describe("no_model", agent=agent_name, setup_route=setup_route)
	provider = row.get("provider") or frappe.db.get_value("AI Model", row["model"], "provider")
	if not provider:
		return describe("no_model", agent=agent_name, setup_route=setup_route)
	try:
		from frappe.utils.password import get_decrypted_password  # noqa: PLC0415

		has_key = bool(get_decrypted_password("AI Provider", provider, "api_key", raise_exception=False))
	except Exception:
		has_key = True  # unreadable: let the run say what is wrong rather than block a working setup
	return None if has_key else describe("no_key", provider=provider, setup_route=setup_route)
