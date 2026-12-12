"""In-memory approve-once grants for Try-panel draft tests.

A draft test keeps no records, so a parked call cannot be resumed through ``Agent Tool Confirmation``.
Instead the user approves the parked call in the Try panel and the same prompt is re-run with a grant
``(tool, grant_key)``. The grant lives only on ``frappe.local`` for that one request, is bound to the
draft run id, and is consumed by the first matching call, so it can run at most once and never persists.
"""

from __future__ import annotations

import frappe

_KEY = "huf_draft_approvals"
# Injected per run, so they differ between the parked run and the re-run; never part of the grant key.
_RUN_SCOPED_ARGS = ("agent_run_id", "conversation_id", "call_id", "tool_call_id", "agent_name")
MAX_GRANTS = 10


def clean_grants(raw) -> list[dict]:
	"""Validate the client payload: a list of ``{tool, grant_key}`` strings (JSON string accepted)."""
	import json

	if isinstance(raw, str):
		raw = json.loads(raw) if raw.strip() else []
	if not raw:
		return []
	if not isinstance(raw, list) or len(raw) > MAX_GRANTS:
		frappe.throw(frappe._("approved_calls must be a list of at most {0} entries.").format(MAX_GRANTS), frappe.ValidationError)
	out = []
	for item in raw:
		tool, digest = (item or {}).get("tool"), (item or {}).get("grant_key")
		if not isinstance(tool, str) or not isinstance(digest, str) or not tool or not digest:
			frappe.throw(frappe._("Each approved call needs a tool and a grant_key."), frappe.ValidationError)
		out.append({"tool": tool, "grant_key": digest})
	return out


def grant_key(tool_name: str, args: dict) -> str:
	"""HMAC of the tool, its bound arguments and nothing run-specific: stable across the parked run and its re-run."""
	from huf.ai import tool_confirmation as tc
	from huf.ai.tool_confirmation import flow_publish

	stable = {k: v for k, v in tc.canonical_args(args).items() if k not in _RUN_SCOPED_ARGS}
	return tc.args_hash({"tool": tool_name, "args": flow_publish.bind_request(tool_name, stable)})


def set_grants(run_id: str, grants: list[dict]) -> None:
	setattr(frappe.local, _KEY, {"run_id": run_id, "grants": [dict(g) for g in grants]})


def clear_grants() -> None:
	if hasattr(frappe.local, _KEY):
		delattr(frappe.local, _KEY)


def consume(tool_name: str, args: dict, agent_run_id) -> bool:
	"""True (once) when a grant for exactly this tool and these arguments exists for this draft run."""
	state = getattr(frappe.local, _KEY, None)
	if not state or not agent_run_id or state["run_id"] != agent_run_id:
		return False
	try:
		digest = grant_key(tool_name, args)
	except Exception:
		return False
	for grant in state["grants"]:
		if grant["tool"] == tool_name and grant["grant_key"] == digest:
			state["grants"].remove(grant)
			return True
	return False
