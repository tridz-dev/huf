"""Declarative registry of DeskAI action kinds.

Entries are metadata only: the handler is an optional dotted path or callable
that a dedicated confirmation route may resolve later. Registering a kind does
not enable it; ``policy_capability`` names the ``allowed_actions`` setting that
must still be granted by site policy.
"""

# ruff: noqa: TRY003

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from huf.ai.deskai.contracts import ContractError

Handler = Callable[..., Any] | str | None


@dataclass(frozen=True)
class ActionSpec:
	"""Immutable description of one registered action kind."""

	kind: str
	handler: Handler
	policy_capability: str
	requires_confirmation: bool


_REGISTRY: dict[str, ActionSpec] = {}


def register(
	kind: str,
	handler: Handler,
	policy_capability: str,
	requires_confirmation: bool,
) -> ActionSpec:
	"""Register ``kind`` once; reject malformed or duplicate registrations."""
	_require_name(kind, "kind")
	_require_name(policy_capability, "policy_capability")
	if handler is not None and not callable(handler) and not isinstance(handler, str):
		raise ContractError("handler must be callable, a dotted path, or None")
	if type(requires_confirmation) is not bool:
		raise ContractError("requires_confirmation must be a boolean")
	if kind in _REGISTRY:
		raise ContractError(f"action kind is already registered: {kind}")
	spec = ActionSpec(kind, handler, policy_capability, requires_confirmation)
	_REGISTRY[kind] = spec
	return spec


def get(kind: str) -> ActionSpec:
	"""Return the spec for ``kind`` or reject an unknown kind."""
	spec = _REGISTRY.get(kind) if isinstance(kind, str) else None
	if spec is None:
		raise ContractError(f"unknown action kind: {kind!r}")
	return spec


def kinds() -> frozenset[str]:
	return frozenset(_REGISTRY)


def _require_name(value: Any, name: str) -> None:
	if not isinstance(value, str) or not value.strip():
		raise ContractError(f"{name} must be a non-empty string")


# Declarative entries for existing Studio actions; their routes live in the
# studio_*_api modules and are not imported here.
register("studio_draft_text", None, "studio_draft_text", True)
register("studio_draft_patch", None, "studio_draft_patch", True)
register("studio_publish_page", None, "studio_publish_page", True)
register("studio_restore_page", None, "studio_restore_page", True)
