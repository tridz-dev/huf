"""Idempotent tool-call replay across run attempts (T01-PR4).

A provider re-issues tool calls under NEW tool_call ids when a run is retried, so the key
cannot be the provider id. It is attempt-independent instead:
``sha256(run, ledger.call_sig(tool, args), ordinal)`` where ``ordinal`` counts identical
(tool, args) calls within the attempt (the desktop replay guard uses the same idea).
Only the hash is stored, never the raw args twice.

On attempt > 1, a call whose key has a ``Completed`` ledger row from an earlier attempt:
- ``write`` / ``external``: answered from the stored result, never re-executed;
- ``read``: re-executed (fresh data, no side effect).

The ledger is the ``Agent Tool Call`` row itself (``idempotency_key``, ``effect_class``,
``attempt``, ``replayed``). Dark unless ``huf_run_leases`` is on.
"""

from __future__ import annotations

import hashlib
import json
import threading

import frappe

from huf.ai.runtime import leases
from huf.ai.runtime.ledger import call_sig

READ, WRITE, EXTERNAL = "read", "write", "external"

_READ_TYPES = frozenset(
	{
		"Get Document",
		"Get Multiple Documents",
		"Get List",
		"Get Amended Document",
		"Get Report Result",
		"Get Value",
		"GET",
		"Get Conversation Data",
		"Load Conversation Data",
		"Perplexity Search",
		"Search Memory Records",
		"Get Memory Record",
	}
)
_WRITE_TYPES = frozenset(
	{
		"Create Document",
		"Create Multiple Documents",
		"Update Document",
		"Update Multiple Documents",
		"Delete Document",
		"Delete Multiple Documents",
		"Submit Document",
		"Cancel Document",
		"Set Value",
		"Attach File to Document",
		"Set Conversation Data",
		"Save Memory Record",
		"Archive Memory Record",
		"Promote Memory to Knowledge",
	}
)
_READ_PREFIXES = ("get_", "list_", "search_", "read_", "fetch_", "find_", "lookup_", "query_")

_lock = threading.Lock()
_ordinals: dict[tuple[str, int], dict[str, int]] = {}
_pending: dict[tuple[str, str], dict] = {}  # (run, provider call_id) -> stamp for process_tool_call


def classify(tool_name: str | None, tool_type: str | None = None) -> str:
	"""Effect class of a tool. Site override ``huf_tool_effect_classes`` ({tool: class}) wins;
	unknown tools are ``external`` (conservative: never blindly re-executed)."""
	overrides = frappe.conf.get("huf_tool_effect_classes") or {}
	if isinstance(overrides, dict) and overrides.get(tool_name) in (READ, WRITE, EXTERNAL):
		return overrides[tool_name]
	if tool_type in _READ_TYPES:
		return READ
	if tool_type in _WRITE_TYPES:
		return WRITE
	if not tool_type and (tool_name or "").lower().startswith(_READ_PREFIXES):
		return READ
	return EXTERNAL


def _tool_type(tool_name):
	try:
		return frappe.db.get_value("Agent Tool Function", {"tool_name": tool_name}, "types")
	except Exception:
		return None


def make_key(run_id: str, tool_name: str, args, ordinal: int) -> str:
	return hashlib.sha256(f"{run_id}\0{call_sig(tool_name, args)}\0{ordinal}".encode()).hexdigest()


def next_ordinal(run_id: str, attempt: int, sig: str) -> int:
	with _lock:
		counts = _ordinals.setdefault((run_id, attempt), {})
		counts[sig] = counts.get(sig, 0) + 1
		return counts[sig]


def reset_attempt(run_id: str):
	"""Forget in-process ordinals of a run (called when an attempt starts)."""
	with _lock:
		for k in [k for k in _ordinals if k[0] == run_id]:
			_ordinals.pop(k, None)


def find_replay(run_id: str, key: str, attempt: int):
	"""Completed ledger row for ``key`` from an EARLIER attempt, or None."""
	rows = frappe.get_all(
		"Agent Tool Call",
		filters={
			"agent_run": run_id,
			"idempotency_key": key,
			"status": "Completed",
			"attempt": ["<", attempt],
		},
		fields=["name", "tool_result", "effect_class"],
		order_by="creation asc",
		limit=1,
	)
	return rows[0] if rows else None


def _result_text(stored) -> str:
	if isinstance(stored, str):
		try:
			stored = json.loads(stored)
		except ValueError:
			return stored
	if isinstance(stored, dict) and set(stored) == {"output"}:
		return str(stored["output"])
	return json.dumps(stored, default=str)


def stamp(run_id: str, call_id: str | None, info: dict):
	"""Record the ledger stamp for a provider call id; applied to the row now or on insert."""
	if not call_id:
		return
	name = frappe.db.get_value("Agent Tool Call", {"agent_run": run_id, "call_id": call_id}, "name")
	if name:
		frappe.db.set_value("Agent Tool Call", name, info, update_modified=False)
	else:
		with _lock:
			_pending[(run_id, call_id)] = info


def take_pending(run_id, call_id) -> dict:
	"""Stamp waiting for a not-yet-inserted Agent Tool Call row (used by process_tool_call)."""
	if not run_id or not call_id:
		return {}
	with _lock:
		return _pending.pop((run_id, call_id), None) or {}


def has_unsafe_effect(run_id: str) -> bool:
	"""True when an ``external`` call of this run is in an unknown state (Queued/Started/Awaiting Approval):
	it may or may not have reached the outside world, so the run must not auto-retry."""
	return bool(
		frappe.db.exists(
			"Agent Tool Call",
			{"agent_run": run_id, "effect_class": EXTERNAL, "status": ["in", ["Queued", "Started", "Awaiting Approval"]]},
		)
	)


def _run_attempt(run_id) -> int:
	try:
		return int(frappe.db.get_value("Agent Run", run_id, "attempt") or 0)
	except Exception:
		return 0


def wrap_tools(tools: list) -> list:
	"""Wrap each SDK FunctionTool's ``on_invoke_tool`` with the replay guard (in place)."""
	if not leases.enabled():
		return tools
	for tool in tools or []:
		inner = getattr(tool, "on_invoke_tool", None)
		if inner is None or getattr(inner, "_huf_idem", False):
			continue
		try:
			tool.on_invoke_tool = _guarded(tool.name, inner)
		except (AttributeError, TypeError):
			continue
	return tools


def _guarded(tool_name, inner):
	async def on_invoke_tool(ctx=None, args_json: str | None = None) -> str:
		run_id = frappe.flags.get("huf_current_agent_run_id")
		attempt = _run_attempt(run_id) if run_id else 0
		if not run_id or attempt < 1:
			return await inner(ctx, args_json)
		raw = args_json if args_json is not None else (ctx if isinstance(ctx, str) else None)
		try:
			args = json.loads(raw or "{}")
		except ValueError:
			args = raw
		sig = call_sig(tool_name, args)
		key = make_key(run_id, tool_name, args, next_ordinal(run_id, attempt, sig))
		effect = classify(tool_name, _tool_type(tool_name))
		call_id = getattr(ctx, "tool_call_id", None)
		info = {"idempotency_key": key, "effect_class": effect, "attempt": attempt}
		if attempt > 1 and effect in (WRITE, EXTERNAL):
			prior = find_replay(run_id, key, attempt)
			if prior:
				stamp(run_id, call_id, {**info, "replayed": 1})
				return _result_text(prior.get("tool_result"))
		stamp(run_id, call_id, info)
		return await inner(ctx, args_json)

	on_invoke_tool._huf_idem = True
	return on_invoke_tool
