# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""What a create or patch answer carries besides the write itself, so that the agent needs no second call.

Both parts run after the write succeeded and never undo or fail it: a problem is reported in the answer.
"""

from __future__ import annotations

from typing import Any

import frappe

from huf.ai.external.pages import gate, publish
from huf.ai.external.pages.errors import PageError, translate

MAX_ISSUES = 12
_CHECKED = ("rendered", "lint", "sources")


def _problem(exc: Exception, what: str) -> dict[str, Any]:
	err = translate(exc)
	if err.code == "execution_failed":
		frappe.log_error(title=f"page {what} after a write failed")
		return {"code": err.code, "message": f"The draft is saved, but the {what} step failed."}
	return err.payload() if isinstance(err, PageError) else {"code": err.code, "message": err.message}


def _saved(result: dict) -> list[dict]:
	return result.get("pages") or [result]


def add(context, adapter: Any, surface: str, result: dict, args: dict) -> dict[str, Any]:
	"""``result`` plus the check (unless ``check`` is false) and the approval request (when ``publish`` is true)."""
	out = dict(result)
	if args.get("check", True):
		out.update(_check(adapter, result))
	if args.get("publish"):
		asked = [_ask(context, surface, made) for made in _saved(result)]
		out["publish"] = asked if result.get("pages") else asked[0]
	return out


def _check(adapter: Any, result: dict) -> dict[str, Any]:
	"""The render and data part of ``huf_page_check``. The findings of the write are already in ``result``."""
	found: dict[str, Any] = {}
	for made in _saved(result):
		try:
			with gate.atomic():
				checked = adapter.check(made["page"])
		except Exception as exc:  # noqa: BLE001 - advice about a page that is already saved
			return {"check_error": _problem(exc, "check")}
		for key in _CHECKED:
			value = checked.get(key)
			if isinstance(value, list):
				found.setdefault(key, []).extend(item for item in value if item not in found[key])
			elif value:
				found[key] = value
	if (found.get("rendered") or {}).get("ok", True) is None:
		del found["rendered"]  # Studio renders in the browser: nothing was rendered here
	lint = found.get("lint")
	if isinstance(lint, dict) and isinstance(lint.get("issues"), list):
		if not lint["issues"]:
			del found["lint"]
		else:
			found["lint"] = {**lint, "issues": lint["issues"][:MAX_ISSUES]}
	return found


def _ask(context, surface: str, made: dict) -> dict[str, Any]:
	try:
		asked = publish.publish(context, surface, made["page"], str(made["revision"]))
	except Exception as exc:  # noqa: BLE001 - the draft stays; the agent can ask again
		return {"page": made["page"], "error": _problem(exc, "publish request")}
	return {"page": made["page"], **asked}
