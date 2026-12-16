"""Authenticated API for the canonical DeskAI settings document."""

# Contract errors intentionally carry precise, dynamic field-level diagnostics.
# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError, require_current_revision, validate_settings

SETTINGS_DOCTYPE = "Huf DeskAI Settings"
EDITABLE_FIELDS = (
	"enabled",
	"default_agent",
	"allowed_actions",
	"launcher_position",
	"launcher_style",
	"voice_enabled",
	"max_approval_mode",
)


@frappe.whitelist(methods=["GET"])
def get_settings() -> dict[str, Any]:
	"""Return the allowlisted settings and the revision used for optimistic writes."""
	return _get_settings()


def _get_settings() -> dict[str, Any]:
	_require_admin("read")
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	return _response(settings)


@frappe.whitelist(methods=["POST"])
def save_settings(payload: Any = None) -> dict[str, Any]:
	"""Save a strict settings update if its reviewed revision is still current."""
	return _save_settings(payload)


def _save_settings(payload: Any = None) -> dict[str, Any]:
	_require_admin("write")
	data = _object(payload)
	if set(data) != {"version", "expected_revision", "settings"}:
		raise ContractError("settings update must contain version, expected_revision, and settings")
	if type(data["version"]) is not int or data["version"] != 1:
		raise ContractError("unsupported contract version")
	settings_data = validate_settings(data["settings"])
	if not isinstance(data["expected_revision"], str) or not data["expected_revision"].strip():
		raise ContractError("expected_revision must be a non-empty string")

	# Lock a stable row even when the singleton has no saved values yet.
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	try:
		require_current_revision(data["expected_revision"], _revision(settings))
	except ContractError as exc:
		frappe.throw(str(exc), frappe.TimestampMismatchError)

	if (
		settings_data["enabled"]
		and settings.cutover_status != "Suppression Verified"
		and (settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings"))
	):
		frappe.throw(
			"DeskAI cannot be enabled until legacy launcher suppression is verified",
			frappe.ValidationError,
		)

	before = _settings_payload(settings)
	for field in EDITABLE_FIELDS:
		if field not in settings_data:  # optional field omitted by an older client: keep the stored value
			continue
		value = settings_data[field]
		if field == "allowed_actions":
			value = json.dumps(value, separators=(",", ":"))
		elif field in ("enabled", "voice_enabled"):
			value = int(value)
		setattr(settings, field, value)

	if before != _settings_payload(settings):
		settings.policy_generation = int(settings.policy_generation or 0) + 1
	# Singleton writes bypass doctype permissions; re-assert the admin gate immediately before it.
	_require_admin("write")
	settings.save(ignore_permissions=True)
	if settings_data["default_agent"]:
		from huf.ai.deskai.tools.declarations import attach_to_agent

		attach_to_agent(settings_data["default_agent"], authorized=True)
	return _response(settings)


def _require_admin(permission: str) -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if "System Manager" not in frappe.get_roles(user):
		frappe.throw("System Manager access is required", frappe.PermissionError)
	if not frappe.has_permission(SETTINGS_DOCTYPE, ptype=permission, user=user):
		frappe.throw("You do not have permission to access DeskAI settings", frappe.PermissionError)
	return user


def _response(settings: Any) -> dict[str, Any]:
	return {
		"settings": _settings_payload(settings),
		"revision": _revision(settings),
		"cutover_status": settings.cutover_status,
		"override_conflicts": _override_conflicts(),
	}


def _override_conflicts() -> list[str]:
	from huf.ai.deskai import suppression

	try:
		return suppression.conflicting_overrides()
	except Exception:  # noqa: BLE001 - a status probe must never break the settings page
		return []


def _settings_payload(settings: Any) -> dict[str, Any]:
	allowed_actions = settings.allowed_actions
	if isinstance(allowed_actions, str):
		try:
			allowed_actions = json.loads(allowed_actions or "[]")
		except (TypeError, json.JSONDecodeError):
			allowed_actions = []
	return {
		"version": 1,
		"enabled": bool(settings.enabled),
		"default_agent": settings.default_agent or None,
		"allowed_actions": allowed_actions,
		"launcher_position": settings.launcher_position,
		"launcher_style": settings.launcher_style,
		"voice_enabled": bool(settings.voice_enabled),
		"max_approval_mode": getattr(settings, "max_approval_mode", None) or "ask",
	}


def _revision(settings: Any) -> str:
	"""Use a stable token even when Frappe synthesizes an unsaved singleton."""
	canonical = json.dumps(
		{
			"settings": _settings_payload(settings),
			"policy_generation": int(settings.policy_generation or 0),
			"cutover_status": settings.cutover_status,
		},
		sort_keys=True,
		separators=(",", ":"),
	)
	return hashlib.sha256(canonical.encode()).hexdigest()


def _object(value: Any) -> dict[str, Any]:
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except json.JSONDecodeError as exc:
			raise ContractError("settings update must be valid JSON") from exc
	if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
		raise ContractError("settings update must be an object")
	return dict(value)
