"""Durable one-time DeskAI action approval storage.

Only a dedicated authenticated confirmation route may call ``claim_approval``.
Provider callbacks and agent tools may create proposals, but cannot issue or
claim human approval. The caller owns the surrounding request transaction and
must keep it open through target revalidation and the eventual write.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any

import frappe

from huf.ai.deskai.action_policy import ActionBinding, assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError

DOCTYPE = "Huf DeskAI Action Approval"


def issue_approval(action: Any, *, policy_generation: int, ttl_seconds: int = 300) -> str:
	"""Persist a proposal and return an opaque id for an on-screen confirmation.

	Identity and site are always read from the current Frappe request. This
	function does not record a human decision.
	"""
	if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 3600:
		raise ContractError("ttl_seconds must be between 1 and 3600")
	binding = build_binding(
		action,
		actor=_identity(),
		site=_site(),
		policy_generation=policy_generation,
		expires_at=int(time.time()) + ttl_seconds,
	)
	opaque_id = secrets.token_urlsafe(32)
	request_key = _request_key(binding)
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"name": opaque_id,
			"request_key": request_key,
			"actor": binding.actor,
			"site": binding.site,
			"action_kind": binding.kind,
			"target_doctype": binding.doctype,
			"target_name": binding.docname,
			"context_id": binding.context_id,
			"expected_revision": binding.expected_revision,
			"arguments_hash": binding.arguments_hash,
			"idempotency_key": binding.idempotency_key,
			"policy_generation": binding.policy_generation,
			"expires_at": binding.expires_at,
			"status": "Pending",
		}
	)
	doc.flags.deskai_server_write = True
	doc.insert(ignore_permissions=True, set_name=opaque_id)
	return opaque_id


def claim_approval(
	approval_id: str,
	action: Any,
	*,
	policy_generation: int,
	now: int | None = None,
) -> ActionBinding:
	"""Atomically consume one pending approval inside the caller's transaction.

	The row lock is intentionally held until the request commits or rolls back;
	callers must recheck permissions, revision and policy immediately before
	committing the action in this same transaction.
	"""
	if not isinstance(approval_id, str) or len(approval_id) < 32:
		raise ContractError("invalid approval id")
	actor, site = _identity(), _site()
	timestamp = int(time.time()) if now is None else now
	# Frappe supports SELECT ... FOR UPDATE on MariaDB and PostgreSQL.
	row = frappe.db.sql(
		"select name, actor, site, action_kind, target_doctype, target_name, context_id, "
		"expected_revision, arguments_hash, idempotency_key, policy_generation, expires_at, status "
		"from `tabHuf DeskAI Action Approval` where name=%s for update",
		approval_id,
		as_dict=True,
	)
	if not row:
		raise ContractError("approval not found")
	record = row[0]
	if record.status != "Pending":
		raise ContractError("approval has already been claimed")
	approved = ActionBinding(
		actor=record.actor,
		site=record.site,
		kind=record.action_kind,
		doctype=record.target_doctype,
		docname=record.target_name,
		context_id=record.context_id,
		expected_revision=record.expected_revision,
		arguments_hash=record.arguments_hash,
		idempotency_key=record.idempotency_key,
		policy_generation=int(record.policy_generation),
		expires_at=int(record.expires_at),
	)
	current = build_binding(
		action,
		actor=actor,
		site=site,
		policy_generation=policy_generation,
		expires_at=approved.expires_at,
	)
	assert_binding_matches(approved, current, now=timestamp)
	changed = frappe.db.sql(
		"update `tabHuf DeskAI Action Approval` set status='Claimed' where name=%s and status='Pending'",
		approval_id,
	)
	# Row lock serializes contenders; the conditional update is a second guard.
	if changed is not None and changed == 0:
		raise ContractError("approval has already been claimed")
	return approved


def _identity() -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		raise ContractError("authenticated identity is required")
	return user


def _site() -> str:
	site = getattr(getattr(frappe, "local", None), "site", None)
	if not site:
		raise ContractError("current site is required")
	return site


def _request_key(binding: ActionBinding) -> str:
	value = "\0".join((binding.actor, binding.site, binding.idempotency_key))
	return hashlib.sha256(value.encode()).hexdigest()
