"""Shared helpers for the Decision Runtime API."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from huf.permissions import has_capability



def require_capability(capability: str) -> None:
	"""Throw a PermissionError unless the current session user holds ``capability``."""
	if not has_capability(frappe.session.user, capability):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _is_admin(user: str | None = None) -> bool:
	return has_capability(user or frappe.session.user, "decision.admin")


def _json_arg(value: Any) -> Any:
	"""Decode a JSON-string argument (how dict/list kwargs usually arrive over HTTP).

	Matches the existing convention (e.g. ``huf/ai/flow_api.py``:
	``json.loads(x) if isinstance(x, str) else x``) -- a caller that already passed a
	dict/list (Desk JS, or a Python test calling the function directly) is left alone.
	"""
	if isinstance(value, str):
		stripped = value.strip()
		if not stripped:
			return None
		return json.loads(stripped)
	return value


# -- run_decision ----------------------------------------------------------------------------
