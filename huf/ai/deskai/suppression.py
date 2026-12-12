"""Suppress the legacy DeskAI launcher from outside while Huf has taken over.

The legacy widget decides whether to boot with ``frappe.db.get_single_value("DeskAI
Settings", "enabled")``, which calls ``frappe.client.get_single_value``. Huf registers an
``override_whitelisted_methods`` entry for that exact endpoint: during takeover the legacy
``enabled`` lookup answers ``0`` so the widget never boots, whatever the legacy singleton
holds (disabled, missing, or null). ``verify_suppression`` proves the override is registered
and effective and is the only writer of ``Suppression Verified``.
"""

# ruff: noqa: TRY003
from __future__ import annotations

import json
import os
from typing import Any

import frappe

from huf.ai.api_support import require_permission

LEGACY_DOCTYPE = "DeskAI Settings"
SETTINGS_DOCTYPE = "Huf DeskAI Settings"
ORIGINAL_METHOD = "frappe.client.get_single_value"
OVERRIDE_METHOD = "huf.ai.deskai.suppression.get_single_value"
CLIENT_GUARD_MARKER = "huf-deskai-suppress-guard"
BUNDLE_PATH = ("public", "js", "huf_deskai.bundle.js")
VERIFIED = "Suppression Verified"
REQUIRED = "Cutover Required"


def takeover_active() -> bool:
	"""True when Huf is enabled and its cutover has been verified."""
	if not frappe.db.exists("DocType", SETTINGS_DOCTYPE):
		return False
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	return bool(settings.enabled) and settings.cutover_status == VERIFIED


def _is_legacy_enabled_lookup(doctype: Any, field: Any) -> bool:
	return doctype == LEGACY_DOCTYPE and field == "enabled"


@frappe.whitelist()
def get_single_value(doctype: str, field: str):
	"""Override of ``frappe.client.get_single_value`` (same signature and permissions)."""
	require_permission(frappe.has_permission(doctype), f"No permission for {doctype}")
	if _is_legacy_enabled_lookup(doctype, field) and (
		getattr(frappe.flags, "huf_deskai_force_takeover", False) or takeover_active()
	):
		return 0
	from frappe.client import get_single_value as original

	return original(doctype, field)


def _check_override_registered() -> str | None:
	registered = frappe.get_hooks("override_whitelisted_methods", {}).get(ORIGINAL_METHOD, [])
	if not registered or registered[-1] != OVERRIDE_METHOD:
		return f"{OVERRIDE_METHOD} is not the effective override of {ORIGINAL_METHOD}: {registered}"
	return None


def conflicting_overrides() -> list[str]:
	"""Other apps overriding ``frappe.client.get_single_value`` alongside Huf's override.

	Frappe resolves the last registered override, so a second app can silently replace ours
	(or be replaced by it). Reported in the settings status so an admin can resolve the clash.
	"""
	registered = frappe.get_hooks("override_whitelisted_methods", {}).get(ORIGINAL_METHOD, [])
	return [method for method in registered if method != OVERRIDE_METHOD]


def _check_override_effective() -> str | None:
	"""Resolve the endpoint as the request handler does and call it with takeover forced."""
	resolved = frappe.override_whitelisted_method(ORIGINAL_METHOD)
	if resolved != OVERRIDE_METHOD:
		return f"handler resolves {ORIGINAL_METHOD} to {resolved}"
	function = frappe.get_attr(resolved)
	if function not in frappe.whitelisted:
		return f"{resolved} is not whitelisted"
	frappe.flags.huf_deskai_force_takeover = True
	try:
		if function(LEGACY_DOCTYPE, "enabled") != 0:
			return "legacy enabled lookup is not forced to 0 during takeover"
	finally:
		frappe.flags.huf_deskai_force_takeover = False
	return None


def _built_bundle_path() -> str | None:
	"""The built Desk bundle (what browsers load), if assets have been built."""
	assets = os.path.join(frappe.local.sites_path, "assets")
	try:
		with open(os.path.join(assets, "assets.json"), encoding="utf-8") as manifest:
			built = json.load(manifest).get("huf_deskai.bundle.js")
	except (OSError, ValueError):
		return None
	path = os.path.join(assets, built.removeprefix("/assets/")) if built else ""
	return path if built and os.path.exists(path) else None


def _check_client_guard() -> str | None:
	"""Both the served source (hooks include it by path) and any built bundle must carry the guard."""
	paths = [frappe.get_app_path("huf", *BUNDLE_PATH)]
	built = _built_bundle_path()
	if built:
		paths.append(built)
	for path in paths:
		if not os.path.exists(path):
			return f"Desk bundle {os.path.basename(path)} is missing"
		with open(path, encoding="utf-8") as bundle:
			if CLIENT_GUARD_MARKER not in bundle.read():
				return f"Desk bundle {os.path.basename(path)} has no client-side suppression guard"
	return None


def run_checks() -> list[str]:
	return [
		problem
		for problem in (_check_override_registered(), _check_override_effective(), _check_client_guard())
		if problem
	]


def verify_suppression() -> dict[str, Any]:
	"""Run the checks and set ``cutover_status`` accordingly. Needs legacy installed."""
	if not frappe.db.exists("DocType", SETTINGS_DOCTYPE) or not frappe.db.exists("DocType", LEGACY_DOCTYPE):
		return {"verified": False, "problems": ["legacy DeskAI not installed; nothing to suppress"]}
	problems = run_checks()
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	target = VERIFIED if not problems else REQUIRED
	if settings.cutover_status != target:
		settings.cutover_status = target
		settings.save(ignore_permissions=True)
	return {"verified": not problems, "problems": problems, "cutover_status": target}


def after_migrate():
	"""Re-verify on every migrate (the snapshot patch may have reset the status)."""
	verify_suppression()


@frappe.whitelist(methods=["POST"])
def reverify() -> dict[str, Any]:
	"""Admin-triggered re-run of the verification routine."""
	require_permission("System Manager" in frappe.get_roles(), "System Manager access is required")
	return verify_suppression()
