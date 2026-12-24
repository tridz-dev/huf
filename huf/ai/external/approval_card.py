# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""What the approver sees for a published-capability approval.

A parked ``mcp_capability:<key>`` row is bound to ``{"capability", "schema_version", "target",
"client", "credential", "arguments"}`` (see ``huf.ai.external.invoke._bound_args``). The card
summary is built from those stored arguments so the person approving sees exactly what will
run, as readable ``key: value`` lines:

* values under secret-looking keys (password, token, api key, ...) are replaced by
  ``[redacted]``;
* each value is cut to ``MAX_VALUE_CHARS``, nesting stops at ``MAX_DEPTH`` and the whole card
  at ``MAX_LINES`` / ``MAX_TOTAL_CHARS``; anything shortened sets ``arguments_truncated``.

The summary is stored on the ``Agent Tool Confirmation`` row (``summary``), which only the
requesting user (``get_pending``, the v1 approvals list) and System Manager can read. The raw
arguments stay in the permlevel-1 ``raw_args`` field.
"""

from __future__ import annotations

import json
import re

import frappe

MAX_VALUE_CHARS = 200
MAX_TOTAL_CHARS = 2000
MAX_LINES = 40
MAX_DEPTH = 4
REDACTED = "[redacted]"

_SECRET_SUBSTRINGS = re.compile(
	r"(passw|passwd|secret|token|api[_-]?key|apikey|private[_-]?key|credential|authorization|cookie)",
	re.I,
)
_SECRET_TOKENS = frozenset({"pin", "otp", "cvv", "cvc", "ssn", "auth", "pwd", "session", "signature"})


def is_secret_key(key) -> bool:
	text = str(key)
	if _SECRET_SUBSTRINGS.search(text):
		return True
	return any(part in _SECRET_TOKENS for part in re.split(r"[^a-z0-9]+", text.lower()))


def _scalar(value) -> tuple[str, bool]:
	text = value if isinstance(value, str) else json.dumps(value, default=str)
	if len(text) > MAX_VALUE_CHARS:
		return text[:MAX_VALUE_CHARS] + "…", True
	return text, False


class _Lines:
	def __init__(self):
		self.lines: list[str] = []
		self.size = 0
		self.truncated = False

	def add(self, path: str, text: str) -> bool:
		line = f"{path}: {text}"
		if len(self.lines) >= MAX_LINES or self.size + len(line) > MAX_TOTAL_CHARS:
			self.truncated = True
			return False
		self.lines.append(line)
		self.size += len(line)
		return True

	def walk(self, value, path: str, depth: int) -> bool:
		"""Append lines for ``value``; False once the card is full."""
		if isinstance(value, dict | list) and not value:
			return self.add(path, "{}" if isinstance(value, dict) else "[]")
		if isinstance(value, dict | list) and depth >= MAX_DEPTH:
			self.truncated = True
			size = len(value)
			return self.add(
				path, f"[nested {'object' if isinstance(value, dict) else 'list'}, {size} item(s) not shown]"
			)
		if isinstance(value, dict):
			for key, child in value.items():
				child_path = f"{path}.{key}" if path else str(key)
				if is_secret_key(key):
					if not self.add(child_path, REDACTED):
						return False
				elif not self.walk(child, child_path, depth + 1):
					return False
			return True
		if isinstance(value, list):
			for i, child in enumerate(value):
				if not self.walk(child, f"{path}[{i}]", depth + 1):
					return False
			return True
		text, cut = _scalar(value)
		self.truncated = self.truncated or cut
		return self.add(path or "(value)", text)


def argument_lines(arguments) -> tuple[list[str], bool]:
	"""Readable, redacted, size-capped ``key: value`` lines for ``arguments``."""
	collector = _Lines()
	if arguments:
		collector.walk(arguments, "", 0)
	return collector.lines, collector.truncated


def build_summary(bound: dict) -> dict:
	"""Confirmation-card summary for a published-capability approval (keeps the generic
	card keys ``action``/``sample`` so every existing approval view renders it)."""
	bound = bound if isinstance(bound, dict) else {}
	key = str(bound.get("capability") or "")
	if key.startswith("@"):  # a reserved name (publishing a page), not a published capability
		from huf.ai.external.pages import publish

		return publish.build_summary(bound)
	title = frappe.db.get_value("MCP Published Capability", {"capability_key": key}, "title") if key else None
	lines, truncated = argument_lines(bound.get("arguments") or {})
	target = bound.get("target") or [None, None]
	client = bound.get("client") or [None, None]
	text = "\n".join(lines) if lines else "(no arguments)"
	if truncated:
		text += "\n(some arguments were shortened)"
	return {
		"action": f"Run capability: {title or key}",
		"recipient_count": None,
		"template": None,
		"channel": "mcp",
		"sample": text,
		"capability": key,
		"title": title or key,
		"target": " ".join(str(p) for p in target if p) or None,
		"requested_via": client[0],
		"arguments": lines,
		"arguments_truncated": truncated,
	}


def notify_owner(request: dict, user: str) -> None:
	"""Realtime ping to the requesting user's own room (no conversation is involved).
	Never raises: a failed publish must not change the invoke outcome."""
	try:
		frappe.publish_realtime(
			event="huf:approval-requested",
			message={"type": "approval-requested", "confirmation": request},
			user=user,
			after_commit=True,
		)
	except Exception:  # noqa: BLE001
		frappe.log_error(title="mcp capability: approval realtime publish failed")
