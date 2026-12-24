"""DeskAI approval modes: ask, auto and full, chosen per conversation under a site ceiling.

A mode only decides whether a proposal the assistant just created is confirmed on the user's
behalf. The confirmation itself is the unchanged ``confirm_*`` route, so the approval binding,
expiry, policy generation, ``allowed_actions`` and Frappe permission checks all still run, and the
approval row is marked ``approval_source = auto_approved``. Nothing here is reachable from client
input except the requested mode, which is clamped to the site ceiling on every read.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import frappe

from huf.ai.api_support import require_permission

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.restore import draft_undo
from huf.ai.deskai.contracts import VERSION, ContractError, user_message
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE

MODES = ("ask", "auto", "full")
DEFAULT_MODE = "ask"
# Risk classes each mode may confirm without a card. Destructive always shows its one card.
AUTO_RISKS = {"ask": frozenset(), "auto": frozenset({"reversible"}), "full": frozenset({"reversible", "risky"})}
MODE_TTL = 6 * 3600
CHAT_CHANNEL = "deskai"
# Kinds whose confirm route also wants the deadline the reviewer saw.
DEADLINE_KINDS = frozenset({"app_blueprint_create", "studio_app_draft_create"})


def _mode_key(conversation_id: str) -> str:
	return f"huf_deskai_mode:{conversation_id}"


def ceiling() -> str:
	"""The site-wide maximum mode; anything unreadable or unknown falls back to ask."""
	try:
		value = frappe.get_single(SETTINGS_DOCTYPE).get("max_approval_mode")
	except Exception:  # noqa: BLE001 - a settings read problem must never widen autonomy
		return DEFAULT_MODE
	return value if value in MODES else DEFAULT_MODE


def clamp(mode: Any, limit: str | None = None) -> str:
	"""Return ``mode`` capped at the site ceiling; an unknown mode is ask."""
	limit = ceiling() if limit is None else limit
	if mode not in MODES or limit not in MODES:
		return DEFAULT_MODE
	return MODES[min(MODES.index(mode), MODES.index(limit))]


def classify(kind: str, review: Mapping[str, Any] | None = None, args: Mapping[str, Any] | None = None) -> str:
	"""Risk class of one proposal; the registry decides, and a few kinds refine it from the review."""
	risk = action_registry.risk_of(kind)
	review, args = review or {}, args or {}
	if kind == "web_page_create" and review.get("published", args.get("published")) is False:
		return "reversible"  # an unpublished page is invisible to the public
	if kind == "builder_publish_page" and review.get("becomes_home"):
		return "destructive"  # changes a site-wide setting, so it always shows its card
	if kind == "studio_app_draft_create":
		return "risky" if review.get("mode") == "add_pages" else "reversible"
	return risk


def allows_auto(mode: str, risk: str) -> bool:
	return risk in AUTO_RISKS.get(mode, frozenset())


def effective_mode(conversation_id: Any, *, channel: str | None = None) -> str:
	"""Mode in force for a conversation: stored choice, clamped to the ceiling, ask outside chat."""
	if not isinstance(conversation_id, str) or not conversation_id.strip():
		return DEFAULT_MODE
	if channel is None:
		channel = frappe.db.get_value("Agent Conversation", conversation_id, "channel")
	if channel != CHAT_CHANNEL:
		return DEFAULT_MODE  # voice, Slack and other channels are capped at ask
	user = getattr(getattr(frappe, "session", None), "user", None)
	raw = frappe.cache().get_value(_mode_key(conversation_id))
	try:
		stored = json.loads(raw) if isinstance(raw, str | bytes) else raw
	except ValueError:
		stored = None
	if not isinstance(stored, Mapping) or stored.get("user") != user:
		return DEFAULT_MODE
	return clamp(stored.get("mode"))


@frappe.whitelist(methods=["POST"])
def set_conversation_mode(conversation_id: str | None = None, mode: str | None = None) -> dict[str, Any]:
	"""Store the caller's chosen mode for one of their own DeskAI conversations (clamped on read)."""
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path != SET_MODE_PATH:
		# Only the user's own browser may change the mode; never an agent tool or server code.
		frappe.throw("The approval mode can only be changed from the DeskAI panel", frappe.PermissionError)
	if mode not in MODES:
		frappe.throw("mode must be ask, auto or full", frappe.ValidationError)
	row = (
		frappe.db.get_value("Agent Conversation", conversation_id, ["owner", "channel"], as_dict=True)
		if isinstance(conversation_id, str) and conversation_id
		else None
	)
	require_permission(
		bool(row) and row.owner == user and row.channel == CHAT_CHANNEL, "Conversation not found or access denied"
	)
	frappe.cache().set_value(
		_mode_key(conversation_id), json.dumps({"user": user, "mode": mode}), expires_in_sec=MODE_TTL
	)
	return get_conversation_mode(conversation_id)


@frappe.whitelist(methods=["GET", "POST"])
def get_conversation_mode(conversation_id: str | None = None) -> dict[str, Any]:
	"""Effective mode, the site ceiling and the modes the picker may offer."""
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	limit = ceiling()
	mode = DEFAULT_MODE
	if isinstance(conversation_id, str) and conversation_id:
		require_permission(
			frappe.db.get_value("Agent Conversation", conversation_id, "owner") == user,
			"Conversation not found or access denied",
		)
		mode = effective_mode(conversation_id)
	return {"version": VERSION, "mode": mode, "ceiling": limit, "modes": list(MODES[: MODES.index(limit) + 1])}


def modes_for_client() -> dict[str, Any]:
	limit = ceiling()
	return {"ceiling": limit, "modes": list(MODES[: MODES.index(limit) + 1])}


SET_MODE_PATH = "/api/method/huf.ai.deskai.modes.approval_modes.set_conversation_mode"


def _is_dedicated_confirm(method: Any) -> bool:
	"""True only for a DeskAI confirm route whose own module lists it as a dedicated confirm path."""
	if not isinstance(method, str) or not method.startswith("huf.ai.deskai."):
		return False
	module_name, _, func = method.rpartition(".")
	if not func.startswith("confirm_"):
		return False
	try:
		import importlib

		module = importlib.import_module(module_name)
	except ImportError:
		return False
	return f"/api/method/{method}" in (getattr(module, "CONFIRM_PATHS", None) or ())


@contextmanager
def _confirmation_scope(confirm_method: str) -> Iterator[None]:
	"""Present the in-process confirm call as a POST to its own dedicated endpoint.

	The confirm routes refuse any other caller (agent tools, custom functions). Only this module,
	after a mode decision, enters the scope, and it restores the previous request on exit.
	"""
	previous = getattr(frappe.local, "request", None)
	# Keep what the publish verification reads from the real request (session cookie, host), or a
	# signed-in-only page could never be verified after an automatic publish.
	frappe.local.request = SimpleNamespace(
		method="POST",
		path=f"/api/method/{confirm_method}",
		cookies=getattr(previous, "cookies", None) or {},
		host_url=getattr(previous, "host_url", None),
		headers=getattr(previous, "headers", None) or {},
	)
	try:
		yield
	finally:
		frappe.local.request = previous


def _approval_status(approval_id: str) -> str | None:
	return frappe.db.get_value("Huf DeskAI Action Approval", approval_id, "status")


def mark_auto_approved(approval_id: str) -> None:
	frappe.db.sql(
		"update `tabHuf DeskAI Action Approval` set approval_source='auto_approved' where name=%s",
		approval_id,
	)


def maybe_auto_apply(
	proposal: dict[str, Any],
	*,
	kind: str,
	review: Mapping[str, Any],
	args: Mapping[str, Any],
	conversation_id: str,
) -> dict[str, Any]:
	"""Confirm ``proposal`` through its normal confirm route when the mode allows; else return it as is.

	On a refusal before the claim (stale revision, expired, no permission, policy off) the approval
	stays pending and the normal card is returned with the reason; after a claim the error is final.
	"""
	try:
		mode = effective_mode(conversation_id)
		risk = classify(kind, review, args)
	except Exception:  # noqa: BLE001 - fail closed: any doubt about the mode means the normal card
		mode, risk = DEFAULT_MODE, "destructive"
	proposal = {**proposal, "approval_mode": mode, "risk": risk}
	if not allows_auto(mode, risk):
		return proposal
	confirm = proposal["confirm"]
	if not _is_dedicated_confirm(confirm.get("method")):
		return {**proposal, "auto_approval": {"applied": False, "reason": "This action always needs your confirmation"}}
	approval_id = proposal["approval_id"]
	payload = dict(confirm["payload"])
	if kind in DEADLINE_KINDS:
		payload["reviewed_expires_at"] = action_claims.approval_expires_at(approval_id)
	before = draft_undo.capture_before(kind, confirm["payload"])
	try:
		with _confirmation_scope(confirm["method"]):
			outcome = frappe.get_attr(confirm["method"])(payload)
	except (ContractError, frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError) as exc:
		reason = user_message(exc) if isinstance(exc, ContractError) else str(exc)
		if _approval_status(approval_id) == "Pending":
			return {**proposal, "auto_approval": {"applied": False, "reason": reason[:500]}}
		return {
			"version": VERSION,
			"status": "error",
			"applied": False,
			"error": f"The change was approved automatically but could not be applied: {reason[:500]}",
		}
	mark_auto_approved(approval_id)
	draft_offer = draft_undo.record_after(approval_id, kind, before, conversation_id) if before else None
	frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	restore = outcome.get("restore") if isinstance(outcome, Mapping) else None
	undo = (
		{"kind": "studio_restore_page", "source_approval_id": approval_id}
		if isinstance(restore, Mapping) and restore.get("available")
		else draft_offer
	)
	applied = {k: v for k, v in proposal.items() if k != "confirm"}
	return {
		**applied,
		"status": "auto_applied",
		"applied": True,
		"auto_approved": True,
		"notice": (
			f"Applied automatically ({mode} mode, {risk} action). The change is already made; "
			"tell the user what was applied and do not ask them to press Apply."
		),
		"outcome": outcome,
		"undo": undo,
	}
