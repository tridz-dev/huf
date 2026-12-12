"""Runner model proxy: request validation, redaction and stream assembly (pure helpers).

Nothing here touches the database or the provider, so every rule is unit tested without a site.
"""

from __future__ import annotations

import json
import re

from .core import ProtocolError

DEFAULT_MAX_REQUEST_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_MESSAGES = 500
DEFAULT_MAX_TOOLS = 128
DEFAULT_MAX_OUTPUT_TOKENS = 16384

REQUEST_KEYS = frozenset({"model", "messages", "tools", "params"})
MESSAGE_ROLES = frozenset({"system", "user", "assistant", "tool", "developer"})
# Sampling and output controls only. Anything that changes where or how the provider is reached
# (api_key, api_base, base_url, headers, custom provider, callbacks...) is rejected, not dropped.
ALLOWED_PARAMS = frozenset(
	{
		"temperature",
		"top_p",
		"max_tokens",
		"stop",
		"seed",
		"tool_choice",
		"response_format",
		"presence_penalty",
		"frequency_penalty",
		"parallel_tool_calls",
		"reasoning_effort",
	}
)

REDACTED = "[redacted]"
_KEY_SHAPES = re.compile(
	r"(sk-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}|xai-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}"
	r"|(?i:bearer)\s+[A-Za-z0-9._\-]{12,}|(?i:api[_-]?key)[\"'=: ]+[A-Za-z0-9._\-]{8,})"
)


def parse_request(raw, max_bytes: int, max_messages: int, max_output_tokens: int) -> dict:
	"""Validate a proxy request and return ``{"model", "messages", "tools", "params"}``.

	Raises ProtocolError (422) for anything malformed, oversized or carrying a forbidden key.
	"""
	if isinstance(raw, (bytes, bytearray)):
		raw = raw.decode("utf-8", "replace")
	if isinstance(raw, str):
		if len(raw.encode()) > max_bytes:
			raise ProtocolError("model request too large")
		try:
			raw = json.loads(raw)
		except ValueError:
			raise ProtocolError("model request is not valid JSON") from None
	if not isinstance(raw, dict):
		raise ProtocolError("model request must be an object")
	if len(json.dumps(raw, default=str).encode()) > max_bytes:
		raise ProtocolError("model request too large")
	extra = set(raw) - REQUEST_KEYS
	if extra:
		raise ProtocolError(f"unsupported request field: {sorted(extra)[0]}")
	model = raw.get("model")
	if model is not None and (not isinstance(model, str) or not model.strip() or len(model) > 140):
		raise ProtocolError("model must be a non-empty string")
	return {
		"model": model.strip() if model else None,
		"messages": _messages(raw.get("messages"), max_messages),
		"tools": _tools(raw.get("tools")),
		"params": _params(raw.get("params"), max_output_tokens),
	}


def _messages(messages, max_messages: int) -> list:
	if not isinstance(messages, list) or not messages:
		raise ProtocolError("messages must be a non-empty list")
	if len(messages) > max_messages:
		raise ProtocolError("too many messages")
	for m in messages:
		if not isinstance(m, dict) or m.get("role") not in MESSAGE_ROLES:
			raise ProtocolError("each message needs a valid role")
	return messages


def _tools(tools) -> list | None:
	if tools in (None, []):
		return None
	if not isinstance(tools, list) or len(tools) > DEFAULT_MAX_TOOLS:
		raise ProtocolError("tools must be a list of at most %d entries" % DEFAULT_MAX_TOOLS)
	for t in tools:
		if (
			not isinstance(t, dict)
			or t.get("type", "function") != "function"
			or not isinstance(t.get("function"), dict)
		):
			raise ProtocolError("each tool must be a function tool")
	return tools


def _params(params, max_output_tokens: int) -> dict:
	if params in (None, {}):
		return {}
	if not isinstance(params, dict):
		raise ProtocolError("params must be an object")
	bad = set(params) - ALLOWED_PARAMS
	if bad:
		raise ProtocolError(f"unsupported model parameter: {sorted(bad)[0]}")
	out = dict(params)
	if "max_tokens" in out:
		mt = out["max_tokens"]
		if not isinstance(mt, int) or isinstance(mt, bool) or mt <= 0:
			raise ProtocolError("max_tokens must be a positive integer")
		out["max_tokens"] = min(mt, max_output_tokens)
	return out


def redact(text, secrets=()) -> str:
	"""Remove known secret values and anything shaped like a provider key or bearer token."""
	text = str(text or "")
	for s in secrets:
		if s and len(str(s)) >= 6:
			text = text.replace(str(s), REDACTED)
	return _KEY_SHAPES.sub(REDACTED, text)


# --------------------------------------------------------------------------
# Response shaping (provider objects or plain dicts)
# --------------------------------------------------------------------------


def _get(obj, key, default=None):
	if obj is None:
		return default
	if isinstance(obj, dict):
		return obj.get(key, default)
	return getattr(obj, key, default)


def _tool_call(tc) -> dict:
	fn = _get(tc, "function") or {}
	return {
		"id": _get(tc, "id"),
		"type": "function",
		"function": {"name": _get(fn, "name"), "arguments": _get(fn, "arguments") or ""},
	}


def message_from_response(resp) -> tuple[dict, str | None]:
	"""Only the fields a runner needs: role, content, tool_calls. Never the raw provider object."""
	choices = _get(resp, "choices") or []
	choice = choices[0] if choices else None
	msg = _get(choice, "message")
	out = {"role": "assistant", "content": _get(msg, "content")}
	tcs = _get(msg, "tool_calls") or []
	if tcs:
		out["tool_calls"] = [_tool_call(tc) for tc in tcs]
	return out, _get(choice, "finish_reason")


class StreamAssembler:
	"""Collects streamed deltas into one assistant message and keeps the last usage seen."""

	def __init__(self):
		self.content: list[str] = []
		self.calls: dict[int, dict] = {}
		self.usage = None
		self.finish_reason = None

	def add(self, chunk) -> dict | None:
		"""Fold one provider chunk in; returns the delta event to forward (or None)."""
		if _get(chunk, "usage"):
			self.usage = _get(chunk, "usage")
		choices = _get(chunk, "choices") or []
		if not choices:
			return None
		choice = choices[0]
		self.finish_reason = _get(choice, "finish_reason") or self.finish_reason
		delta = _get(choice, "delta") or {}
		event = {}
		text = _get(delta, "content")
		if text:
			self.content.append(text)
			event["content"] = text
		parts = []
		for tc in _get(delta, "tool_calls") or []:
			idx = int(_get(tc, "index") or 0)
			slot = self.calls.setdefault(
				idx, {"id": None, "type": "function", "function": {"name": "", "arguments": ""}}
			)
			fn = _get(tc, "function") or {}
			slot["id"] = _get(tc, "id") or slot["id"]
			slot["function"]["name"] += _get(fn, "name") or ""
			slot["function"]["arguments"] += _get(fn, "arguments") or ""
			parts.append(
				{
					"index": idx,
					"id": _get(tc, "id"),
					"function": {"name": _get(fn, "name"), "arguments": _get(fn, "arguments")},
				}
			)
		if parts:
			event["tool_calls"] = parts
		return {"type": "delta", **event} if event else None

	def message(self) -> dict:
		out = {"role": "assistant", "content": "".join(self.content) or None}
		if self.calls:
			out["tool_calls"] = [self.calls[i] for i in sorted(self.calls)]
		return out
