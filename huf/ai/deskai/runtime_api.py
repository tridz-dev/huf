"""Authenticated DeskAI runtime bootstrap and queued conversation entry."""

# ruff: noqa: TRY003
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.chat_api import run_agent_sync_chat
from huf.ai.deskai.contracts import ContractError, validate_context
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload
from huf.permissions import has_capability


def _identity() -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	return user


def _authorize_context(payload: Any, user: str) -> dict[str, Any]:
	context = validate_context(payload)
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if context["docname"]:
		doc = frappe.get_doc(context["doctype"], context["docname"])
		if not frappe.has_permission(context["doctype"], "read", doc=doc, user=user):
			frappe.throw("You do not have permission to access this record", frappe.PermissionError)
		if str(doc.modified) != context["modified"]:
			frappe.throw("DeskAI record context is stale", frappe.TimestampMismatchError)
	return context


def add_boot_info(bootinfo):
	"""Let Desk skip bootstrap requests on an unavailable site."""
	bootinfo.huf_deskai_available = False
	bootinfo.huf_deskai_takeover = False
	bootinfo.huf_generated_workspaces = _generated_workspaces()
	if not frappe.db.exists("DocType", SETTINGS_DOCTYPE):
		return
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	bootinfo.huf_deskai_available = bool(settings.enabled) and _cutover_ready(settings)
	bootinfo.huf_deskai_takeover = (
		bool(settings.enabled) and settings.cutover_status == "Suppression Verified"
	)


def _generated_workspaces():
	try:
		from huf.ai.deskai.app_builder.apply import generated_workspaces

		return generated_workspaces()
	except Exception:
		return []


def _cutover_ready(settings):
	return settings.cutover_status == "Suppression Verified" or (
		settings.cutover_status == "Not Required" and not frappe.db.exists("DocType", "DeskAI Settings")
	)


def _runtime_settings():
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	if not _cutover_ready(settings):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	if not settings.enabled:
		frappe.throw("DeskAI is disabled", frappe.PermissionError)
	return _settings_payload(settings)


@frappe.whitelist(methods=["POST"])
def bootstrap(context: Any = None) -> dict[str, Any]:
	"""Return the safe runtime settings, or {"available": False} when DeskAI is not usable by this user."""
	user = _identity()
	validated_context = _authorize_context(context, user)
	try:
		single = frappe.get_single(SETTINGS_DOCTYPE)
		if _cutover_ready(single) and not single.enabled:
			# ST2-3: off is a state, not an error: no red server message, and the panel can say where to switch it on
			from huf.ai.deskai.setup_help import describe, for_viewer  # noqa: PLC0415

			# R6-6: only someone who can switch it on is told where; others get a generic line
			return {"available": False, "help": for_viewer(describe("disabled"), SETTINGS_DOCTYPE)}
	except Exception:
		pass
	try:
		settings = _runtime_settings()
		settings["default_agent"] = resolve_agent(validated_context, user, settings["default_agent"])
		if settings["default_agent"]:
			_authorize_agent(settings["default_agent"], user)
		settings["agent_display"] = agent_display(settings["default_agent"])
		from huf.ai.deskai.setup_help import setup_issue  # noqa: PLC0415

		settings["setup_issue"] = setup_issue(settings["default_agent"], setup_route=settings["agent_display"].get("setup_route"))
	except (frappe.PermissionError, frappe.ValidationError):
		# Not configured or not allowed: reveal nothing (no settings, agent name or context).
		return {"available": False}
	return {"available": True, "settings": settings, "context": validated_context}


def start_conversation(payload: Any = None) -> dict[str, Any]:
	"""Queue a first message once the DeskAI action policy is available."""
	user = _identity()
	if not isinstance(payload, Mapping) or any(not isinstance(key, str) for key in payload):
		raise ContractError("runtime request must be an object")
	data = dict(payload)
	if set(data) != {"version", "agent_name", "prompt", "context"}:
		raise ContractError("runtime request must contain version, agent_name, prompt, and context")
	if type(data["version"]) is not int or data["version"] != 1:
		raise ContractError("unsupported contract version")
	if not isinstance(data["agent_name"], str) or not data["agent_name"].strip():
		raise ContractError("agent_name must be a non-empty string")
	if not isinstance(data["prompt"], str) or not data["prompt"].strip():
		raise ContractError("prompt must be a non-empty string")
	_authorize_context(data["context"], user)
	settings = _runtime_settings()
	context = validate_context(data["context"])
	if data["agent_name"] != resolve_agent(context, user, settings["default_agent"]):
		frappe.throw("DeskAI can only use the configured assistant", frappe.PermissionError)
	_authorize_agent(data["agent_name"], user)
	result = run_agent_sync_chat(
		agent_name=data["agent_name"],
		prompt=data["prompt"],
		channel_id="deskai",
		create_new=True,
		now=False,
	)
	# Server-stamp the validated Desk context for the model's tools (never taken from tool args).
	if isinstance(result, Mapping) and result.get("conversation_id"):
		from huf.ai.deskai.tools.session import stamp_context

		stamp_context(result["conversation_id"], data["context"])
	return result


def resolve_agent(context: Mapping[str, Any], user: str, default_agent: str | None) -> str | None:
	"""Pick the assistant for this Desk context.

	Apps may register ``deskai_agent_resolvers`` hooks: dotted paths to
	``fn(context, user, default_agent) -> agent_name | None``. The first resolver that names an agent
	the user may use wins (for example an app's own assistant on that app's pages); otherwise the
	configured default stays. A resolver that fails or names an agent the user cannot use is skipped,
	so a resolver can never widen access.
	"""
	try:
		paths = frappe.get_hooks("deskai_agent_resolvers") or []
	except Exception:  # no site loaded (unit tests, scripts): nothing registered
		paths = []
	for path in paths:
		try:
			name = frappe.get_attr(path)(context=dict(context), user=user, default_agent=default_agent)
		except Exception:
			frappe.log_error(title=f"DeskAI agent resolver failed: {path}")
			continue
		if not isinstance(name, str) or not name.strip() or name == default_agent:
			continue
		try:
			_authorize_agent(name, user)
		except (frappe.PermissionError, frappe.ValidationError):
			continue
		return name
	return default_agent


def _authorize_agent(agent_name: str, user: str) -> None:
	try:
		agent = frappe.get_doc("Agent", agent_name)
	except frappe.DoesNotExistError:
		frappe.throw("Agent not found or access denied", frappe.PermissionError)
	from huf.ai.agent.access import assert_agent_access

	assert_agent_access(agent, user=user)
	if not has_capability(user, "agent.use"):
		frappe.throw("You are not authorized to use this agent", frappe.PermissionError)


_DISPLAY_KEYS = ("title", "icon", "placeholder", "color", "setup_route")
# A colour is a hex value (#rgb, #rgba, #rrggbb, #rrggbbaa), an rgb()/rgba()/hsl()/hsla() call with plain numeric
# arguments, or a var(--name) reference; nothing else can reach the panel's CSS custom property.
_CSS_COLOR = re.compile(
	r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})"
	r"|(?:rgba?|hsla?)\([0-9.%, /a-z-]{1,60}\)"
	r"|var\(--[A-Za-z0-9_-]{1,64}\)"
)
_ICON_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def _clean_display(key: str, value) -> str:
	"""Branding text is data for the panel: one line, no control characters, capped; a colour must be a hex
	colour (hex, rgb/hsl or var(--name)) and an icon a plain lucide name; anything else is dropped (the panel falls
	back to its default) and a dropped colour is logged so an admin can see why the brand colour did not apply."""
	if not isinstance(value, str):
		return ""
	text = " ".join("".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in value).split())[:120]
	if key == "color":
		if not text or _CSS_COLOR.fullmatch(text):
			return text
		try:
			frappe.logger("deskai").warning(f"DeskAI agent colour ignored, not a supported CSS colour: {text[:40]!r}")
		except Exception:
			pass
		return ""
	if key == "icon":
		return text if _ICON_NAME.fullmatch(text) else ""
	if key == "setup_route":  # an app's own setup page for the assistant (a Desk route only)
		return text if re.fullmatch(r"/app/[a-z0-9][a-z0-9/_-]{0,120}", text) else ""
	return text


def agent_display(agent_name: str | None) -> dict[str, str]:
	"""Panel branding for the resolved assistant: title, icon, composer placeholder, colour.

	Defaults come from the Agent (``agent_name``, ``agent_icon``, ``agent_color``). Apps may register
	``deskai_agent_display`` hooks: ``fn(agent_name) -> dict | None`` whose keys override the
	defaults (first non-empty value per key wins). ``icon`` is a lucide icon name the panel knows.
	"""
	display = {"title": "Huf AI", "icon": "", "placeholder": "", "color": ""}
	if not agent_name:
		return display
	try:
		row = frappe.db.get_value("Agent", agent_name, ["agent_name", "agent_icon", "agent_color"], as_dict=True) or {}
	except Exception:
		row = {}
	display.update(
		{
			"title": _clean_display("title", row.get("agent_name")) or _clean_display("title", agent_name) or "Huf AI",
			"icon": _clean_display("icon", row.get("agent_icon")),
			"color": _clean_display("color", row.get("agent_color")),
		}
	)
	try:
		paths = frappe.get_hooks("deskai_agent_display") or []
	except Exception:
		paths = []
	overrides: dict[str, str] = {}
	for path in paths:
		try:
			extra = frappe.get_attr(path)(agent_name=agent_name)
		except Exception:
			frappe.log_error(title=f"DeskAI agent display hook failed: {path}")
			continue
		if isinstance(extra, Mapping):
			for key in _DISPLAY_KEYS:
				value = _clean_display(key, extra.get(key))
				if key not in overrides and value:
					overrides[key] = value
	display.update(overrides)
	return display
