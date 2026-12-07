"""Pure action approval bindings for DeskAI.

This module intentionally does not issue or claim approvals. That requires a
durable store with an atomic compare-and-set/consume operation. Frappe's cache
``get_value``/``set_value`` pair cannot provide that guarantee, so callers must
not execute a write based on these bindings until such storage exists.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from huf.ai.deskai.contracts import ContractError, validate_action


@dataclass(frozen=True)
class ActionBinding:
	"""Server-derived identity and immutable action approval inputs."""

	actor: str
	site: str
	kind: str
	doctype: str
	docname: str
	context_id: str
	expected_revision: str
	arguments_hash: str
	idempotency_key: str
	policy_generation: int
	expires_at: int


def build_binding(
	action: Any,
	*,
	actor: str,
	site: str,
	policy_generation: int,
	expires_at: int,
) -> ActionBinding:
	"""Validate a typed action and bind it to server identity and policy state.

	``actor`` and ``site`` must come from the authenticated Frappe session and
	current site, never from browser payload fields.
	"""
	data = validate_action(action)
	_require_identity(actor, "actor")
	_require_identity(site, "site")
	if type(policy_generation) is not int or policy_generation < 0:
		raise ContractError("policy_generation must be a non-negative integer")
	if type(expires_at) is not int or expires_at <= 0:
		raise ContractError("expires_at must be a positive integer timestamp")
	return ActionBinding(
		actor=actor,
		site=site,
		kind=data["kind"],
		doctype=data["target"]["doctype"],
		docname=data["target"]["docname"],
		context_id=data["context_id"],
		expected_revision=data["expected_revision"],
		arguments_hash=hash_arguments(data["args"]),
		idempotency_key=data["idempotency_key"],
		policy_generation=policy_generation,
		expires_at=expires_at,
	)


def assert_binding_matches(
	approved: ActionBinding,
	current: ActionBinding,
	*,
	now: int,
) -> None:
	"""Reject changed inputs, expired approval, or policy generation drift."""
	if type(now) is not int or now < 0:
		raise ContractError("now must be a non-negative integer timestamp")
	if approved.expires_at <= now:
		raise ContractError("approval has expired")
	if approved != current:
		raise ContractError("approval binding does not match current action")


def hash_arguments(arguments: Mapping[str, Any]) -> str:
	"""Hash JSON arguments with deterministic key ordering and strict values."""
	try:
		encoded = json.dumps(
			arguments,
			sort_keys=True,
			separators=(",", ":"),
			ensure_ascii=False,
			allow_nan=False,
		).encode("utf-8")
	except (TypeError, ValueError) as exc:
		raise ContractError("action.args must contain JSON values") from exc
	return hashlib.sha256(encoded).hexdigest()


def _require_identity(value: str, name: str) -> None:
	if not isinstance(value, str) or not value.strip() or value == "Guest":
		raise ContractError(f"{name} must be a resolved authenticated identity")
