"""Validation helpers shared by every block module (no Frappe access here)."""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError

_ID = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def _object(value: Any, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
	if not isinstance(value, Mapping) or set(value) - required - (optional or set()) or required - set(value):
		raise ContractError(f"Expected exactly these fields: {', '.join(sorted(required))}")
	return dict(value)


def _list(value: Any, minimum: int, maximum: int, name: str) -> list[Any]:
	if not isinstance(value, list) or not minimum <= len(value) <= maximum:
		raise ContractError(f"{name} must contain between {minimum} and {maximum} items")
	return value


def _id(value: Any) -> str:
	if not isinstance(value, str) or not _ID.fullmatch(value):
		raise ContractError("IDs must use lowercase letters, numbers and underscores")
	return value


def _text(value: Any, maximum: int) -> str:
	if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum or any(c in value for c in "<>{}"):
		raise ContractError(f"Expected plain text of up to {maximum} characters")
	return value.strip()
