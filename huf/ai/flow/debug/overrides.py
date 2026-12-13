"""Variable overrides and mock output pinning for test runs.

Overrides never touch a live run. They are applied to a copy of a snapshot context, and only a finished test run
(Success, Failed or Cancelled) can be forked with them: the fork is a new test run that starts at the chosen step.
Pinned step outputs (``steps``) are mock outputs: the forked run sees them as what those steps already produced.
"""

from __future__ import annotations

import json

import frappe
from frappe import _

from huf.ai.flow.debug import inspector

MAX_OVERRIDES_BYTES = 64 * 1024
ALLOWED_KEYS = frozenset({"input", "vars", "steps"})
SENTINELS = frozenset({inspector.REDACTED, "***", "******"})
_FORBIDDEN_VAR_KEYS = frozenset({"__node_outputs__", "member", "foreach", "error"})
FORKABLE_STATUSES = ("Success", "Failed", "Cancelled")


def _has_sentinel(value, depth: int = 0) -> bool:
	if depth > 30:
		return True
	if isinstance(value, str):
		return value in SENTINELS
	if isinstance(value, dict):
		return any(_has_sentinel(v, depth + 1) for v in value.values())
	if isinstance(value, (list, tuple)):
		return any(_has_sentinel(v, depth + 1) for v in value)
	return False


def validate(raw, graph: dict | None = None) -> dict:
	"""The overrides as a clean dict, or a ValidationError. ``raw`` may be a JSON string."""
	from huf.ai.flow.engine import strip_reserved_keys

	if raw in (None, "", {}):
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError:
			frappe.throw(_("Overrides are not valid JSON."), frappe.ValidationError)
	if not isinstance(raw, dict):
		frappe.throw(_("Overrides must be an object."), frappe.ValidationError)
	if len(json.dumps(raw, default=str).encode()) > MAX_OVERRIDES_BYTES:
		frappe.throw(_("Overrides are over the 64 KB limit."), frappe.ValidationError)
	unknown = set(raw) - ALLOWED_KEYS
	if unknown:
		frappe.throw(_("Unsupported override keys: {0}").format(", ".join(sorted(map(str, unknown)))), frappe.ValidationError)
	if _has_sentinel(raw):
		frappe.throw(_("Hidden placeholder values cannot be submitted as overrides."), frappe.ValidationError)
	for key, value in raw.items():
		if not isinstance(value, dict):
			frappe.throw(_("overrides.{0} must be an object.").format(key), frappe.ValidationError)
	clean: dict = {}
	if "input" in raw:
		clean["input"] = strip_reserved_keys(raw["input"], graph)
	if "vars" in raw:
		bad = [k for k in raw["vars"] if str(k).startswith("_huf_") or k in _FORBIDDEN_VAR_KEYS]
		if bad:
			frappe.throw(_("Forbidden variable key: {0}").format(bad[0]), frappe.ValidationError)
		clean["vars"] = strip_reserved_keys(raw["vars"], graph)
	if "steps" in raw:
		known = {n.get("id") for n in (graph or {}).get("nodes") or [] if n.get("id")}
		unknown_steps = [k for k in raw["steps"] if k not in known]
		if unknown_steps:
			frappe.throw(_("Unknown step in overrides.steps: {0}").format(unknown_steps[0]), frappe.ValidationError)
		clean["steps"] = dict(raw["steps"])
	return clean


def apply(context: dict, overrides: dict) -> dict:
	"""A copy of ``context`` with the overrides merged in. Pinned steps replace the recorded output of that step."""
	from huf.ai.flow.support import step_keys

	out = dict(context)
	out.update(overrides.get("input") or {})
	if "vars" in overrides:
		out["vars"] = {**(out.get("vars") if isinstance(out.get("vars"), dict) else {}), **overrides["vars"]}
	if "steps" in overrides:
		outputs = out.get("__node_outputs__") if isinstance(out.get("__node_outputs__"), dict) else {}
		out["__node_outputs__"] = {**outputs, **overrides["steps"]}
	out.pop(step_keys.LEDGER_KEY, None)  # the fork runs its steps afresh
	out.pop("foreach", None)
	out.pop("error", None)
	return out


def fork(flow_run_name: str, node_id: str, overrides=None, seq: int | None = None) -> dict:
	"""Start a new test run at ``node_id`` from a finished test run, with ``overrides`` applied.

	The source run is never changed. A run that is still going or waiting is refused.
	"""
	from huf.ai.flow import engine

	source = frappe.get_doc("Agent Flow Run", flow_run_name)
	if source.run_mode != "Test":
		frappe.throw(_("Only test runs can be forked."), frappe.ValidationError)
	if source.status not in FORKABLE_STATUSES:
		frappe.throw(_("Only a finished run can be forked with changes. Wait for it to end."), frappe.ValidationError)
	graph = engine._pinned_version(source).graph
	if node_id not in {n.get("id") for n in graph.get("nodes") or []}:
		frappe.throw(_("Unknown step."), frappe.ValidationError)
	clean = validate(overrides, graph)
	raw = inspector.raw_context(flow_run_name, node_id, seq)
	if raw is None:
		frappe.throw(_("This step cannot be replayed. Its snapshot expired or was too large to keep."))
	try:
		context = json.loads(raw)
	except ValueError:
		context = {}
	context = apply(context if isinstance(context, dict) else {}, clean)
	try:
		payload = json.loads(source.trigger_payload or "{}")
	except ValueError:
		payload = {}
	forked = engine.create_flow_run(
		flow_id=source.flow_id,
		payload=payload if isinstance(payload, dict) else {},
		trigger_type=source.trigger_type or "Manual",
		mode="test",
	)
	forked.db_set({"current_node_id": node_id, "context_json": json.dumps(context, default=str)})
	frappe.db.commit()  # nosemgrep  the fork must exist before the worker picks it up
	frappe.enqueue("huf.ai.flow.engine.run_flow", queue="short", flow_run_name=forked.name)
	return {"flow_run_id": forked.name, "forked_from": source.name, "start_node_id": node_id}
