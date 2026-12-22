"""Strict, side-effect-free validators for the DeskAI V1 wire protocol."""

# Contract errors intentionally carry precise, dynamic field-level diagnostics.
# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

VERSION = 1
ARTIFACT_KINDS = frozenset({"draft_diff", "record", "report_result", "studio_preview", "error", "navigate"})
VOICE_STATES = frozenset({"connecting", "listening", "speaking", "muted", "interrupted", "disconnected"})


class ContractError(ValueError):
	"""Raised when a payload does not match a DeskAI wire contract."""


MAX_SHOWN = 24


class SchemaError(ContractError):
	"""Several structural problems, reported together. ``errors`` holds one line per problem."""

	def __init__(self, errors: list[str]):
		self.errors = list(errors)
		shown = self.errors[:MAX_SHOWN]
		more = len(self.errors) - len(shown)
		lines = [f"{len(self.errors)} problem(s) found; fix all of them and propose again:"]
		lines += [f"{i}. {line}" for i, line in enumerate(shown, 1)]
		if more > 0:
			lines.append(f"...and {more} more")
		super().__init__("\n".join(lines))


_FIELD_LIST = re.compile(r"(unrecognized (?:fields|arguments?))\s*:.*$|(is missing fields)\s*:.*$", re.S)
_DOTTED = re.compile(r"\b[a-z][a-z0-9]*(?:\.[a-z][a-z0-9_]*)+\b")
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_LABELS = {"ref_doctype": "source DocType", "report_name": "report name", "page_name": "page name"}


def user_message(exc: BaseException | str) -> str:
	"""Plain wording for a contract error: no field names, dotted paths or module names."""
	if isinstance(exc, SchemaError):
		return str(exc)  # already worded for the model: paths, given values and allowed values must survive
	text = str(exc)
	if text == "unsupported contract version":
		return "The assistant version is unsupported. Reload the page and try again."
	text = _FIELD_LIST.sub(lambda m: m.group(1) or "is missing fields", text)
	text = _DOTTED.sub(lambda m: m.group(0).rsplit(".", 1)[-1], text)
	text = _SNAKE.sub(lambda m: _LABELS.get(m.group(0), m.group(0).replace("_", " ")), text)
	return text


def _object(value: Any, name: str, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
	if not isinstance(value, Mapping):
		raise ContractError(f"{name} must be an object")
	if any(not isinstance(key, str) for key in value):
		raise ContractError(f"{name} field names must be strings")
	allowed = required | (optional or set())
	unknown = set(value) - allowed
	missing = required - set(value)
	if unknown:
		raise ContractError(f"{name} has unrecognized fields: {', '.join(sorted(unknown))}")
	if missing:
		raise ContractError(f"{name} is missing fields: {', '.join(sorted(missing))}")
	return dict(value)


def _version(payload: dict[str, Any]) -> None:
	if type(payload.get("version")) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")


def _str(value: Any, name: str, *, nullable: bool = False) -> None:
	if nullable and value is None:
		return
	if not isinstance(value, str) or not value.strip():
		raise ContractError(f"{name} must be a non-empty string")


def validate_settings(payload: Any) -> dict[str, Any]:
	"""Validate the canonical settings document or versioned settings update."""
	data = _object(
		payload,
		"settings",
		{
			"version",
			"enabled",
			"default_agent",
			"allowed_actions",
			"launcher_position",
			"launcher_style",
			"voice_enabled",
		},
		{"max_approval_mode"},
	)
	_version(data)
	if "max_approval_mode" in data and data["max_approval_mode"] not in ("ask", "auto", "full"):
		raise ContractError("settings.max_approval_mode must be ask, auto or full")
	for field in ("enabled", "voice_enabled"):
		if type(data[field]) is not bool:
			raise ContractError(f"settings.{field} must be a boolean")
	_str(data["default_agent"], "settings.default_agent", nullable=True)
	if not isinstance(data["allowed_actions"], list) or any(
		not isinstance(item, str) or not item for item in data["allowed_actions"]
	):
		raise ContractError("settings.allowed_actions must be a list of non-empty strings")
	if len(set(data["allowed_actions"])) != len(data["allowed_actions"]):
		raise ContractError("settings.allowed_actions must not contain duplicates")
	for field in ("launcher_position", "launcher_style"):
		_str(data[field], f"settings.{field}")
	return data


def validate_context(payload: Any) -> dict[str, Any]:
	data = _object(
		payload,
		"context",
		{"version", "context_id", "site", "user", "route", "doctype", "docname", "modified"},
		{"selection", "elements", "dialogs", "page"},
	)
	_version(data)
	for field in ("context_id", "site", "user", "route"):
		_str(data[field], f"context.{field}")
	for field in ("doctype", "docname", "modified"):
		_str(data[field], f"context.{field}", nullable=True)
	if (data["doctype"] is None) != (data["docname"] is None):
		raise ContractError("context.doctype and context.docname must both be null or non-null")
	if data["docname"] is not None and data["modified"] is None:
		raise ContractError("context.modified is required for a record identity")
	if "selection" in data and data["selection"] is not None:
		selection = _object(data["selection"], "context.selection", {"kind", "text"}, {"start", "end"})
		_str(selection["kind"], "context.selection.kind")
		if selection["kind"] not in {"text", "table_rows", "field"}:
			raise ContractError("context.selection.kind is unsupported")
		_str(selection["text"], "context.selection.text")
		for field in ("start", "end"):
			if field in selection and (type(selection[field]) is not int or selection[field] < 0):
				raise ContractError(f"context.selection.{field} must be a non-negative integer")
		if ("start" in selection) != ("end" in selection):
			raise ContractError("context.selection start and end must be supplied together")
		if "start" in selection and selection["end"] < selection["start"]:
			raise ContractError("context.selection end must not precede start")
		data["selection"] = selection
	if "elements" in data:
		from huf.ai.deskai.tools.element_context import sanitize_elements

		data["elements"] = sanitize_elements(data["elements"])
	if "dialogs" in data:
		from huf.ai.deskai.tools.element_context import sanitize_dialogs

		data["dialogs"] = sanitize_dialogs(data["dialogs"])
	if "page" in data:
		from huf.ai.deskai.tools.element_context import sanitize_page

		data["page"] = sanitize_page(data["page"])
	return data


def validate_action(payload: Any) -> dict[str, Any]:
	data = _object(
		payload,
		"action",
		{"version", "kind", "target", "args", "context_id", "expected_revision", "idempotency_key"},
	)
	_version(data)
	_str(data["kind"], "action.kind")
	target = _object(data["target"], "action.target", {"doctype", "docname"})
	_str(target["doctype"], "action.target.doctype")
	_str(target["docname"], "action.target.docname")
	if not isinstance(data["args"], Mapping):
		raise ContractError("action.args must be an object")
	_str(data["context_id"], "action.context_id")
	_str(data["expected_revision"], "action.expected_revision")
	_str(data["idempotency_key"], "action.idempotency_key")
	data["target"] = target
	data["args"] = dict(data["args"])
	return data


def validate_artifact(payload: Any) -> dict[str, Any]:
	data = _object(
		payload,
		"artifact",
		{"version", "kind", "artifact_id", "conversation_id", "target_revision", "fields"},
	)
	_version(data)
	_str(data["kind"], "artifact.kind")
	if data["kind"] not in ARTIFACT_KINDS:
		raise ContractError("artifact.kind is unsupported")
	for field in ("artifact_id", "conversation_id"):
		_str(data[field], f"artifact.{field}")
	_str(data["target_revision"], "artifact.target_revision", nullable=True)
	if not isinstance(data["fields"], Mapping):
		raise ContractError("artifact.fields must be an object")
	return data


def validate_voice_event(payload: Any) -> dict[str, Any]:
	data = _object(payload, "voice event", {"version", "session_id", "sequence", "state"})
	_version(data)
	_str(data["session_id"], "voice event.session_id")
	if type(data["sequence"]) is not int or data["sequence"] < 0:
		raise ContractError("voice event.sequence must be a non-negative integer")
	_str(data["state"], "voice event.state")
	if data["state"] not in VOICE_STATES:
		raise ContractError("voice event.state is unsupported")
	return data


def require_current_revision(expected_revision: str, current_revision: str) -> None:
	"""Reject a stale reviewed revision before a caller proceeds with an operation."""
	_str(expected_revision, "expected_revision")
	_str(current_revision, "current_revision")
	if expected_revision != current_revision:
		raise ContractError("stale revision")
