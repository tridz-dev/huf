"""Test payloads and safe dry-runs for the Hub flow builder (T06-PR4).

Two jobs:

* ``generate_payloads`` makes realistic, deterministic sample payloads for a flow's trigger (doc event, webhook,
  schedule, anything else gets an empty object). The pure part (``build_payloads``) takes the DocType fields and a
  link lookup as arguments so it can be tested without a database.
* ``dry_run`` starts a TEST-MODE run through the public ``run_flow`` / ``get_flow_run`` APIs and returns a bounded,
  redacted per-node trace. The mode is hard-coded to ``test``; there is no argument that can make it real, and
  nothing here touches the flow's ``live_send`` switch. Reads still hit real data under the caller's permissions.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from datetime import datetime, timedelta, timezone

import frappe
from frappe import _

from huf.ai.flow.catalog.doc_fields import SKIPPED, kind_of
from huf.ai.flow.testrun import STORED_TEST

MAX_SCENARIOS = 5
DEFAULT_SCENARIOS = 3
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_PREVIEW_CHARS = 500
MAX_TRACE_NODES = 100
MAX_FIELDS = 60
WAIT_SECONDS = 30
POLL_SECONDS = 0.5
RATE_LIMIT_KEY = "huf_hub_flow_dry_run_limit_per_hour"
DEFAULT_RATE_LIMIT = 20
RATE_WINDOW_HOURS = 1
SCENARIO_LABELS = ("typical", "minimal", "edge")
_DONE = ("Success", "Failed", "Cancelled")


def _settled(status) -> bool:
	return status in _DONE or str(status or "").startswith("Waiting")


# --------------------------------------------------------------------------- pure payload synthesis


def _rng(flow_id: str, index: int, extra: str = "") -> random.Random:
	digest = hashlib.sha256(f"{flow_id}|{index}|{extra}".encode()).hexdigest()
	return random.Random(int(digest[:16], 16))  # noqa: S311 (deterministic test data, not crypto)


def _scenario_label(index: int) -> str:
	return SCENARIO_LABELS[index] if index < len(SCENARIO_LABELS) else f"variant-{index + 1}"


def synthesize_value(field, rng: random.Random, variant: str, link_lookup=None):
	"""One value that fits ``field``'s type. ``field`` needs ``fieldtype``, ``fieldname`` and optionally ``options``.

	``variant`` "edge" gives boundary values (zero, empty-ish, long text). Returns ``None`` when no sensible value
	exists (a Link with no readable record); callers drop those keys.
	"""
	ftype = field.fieldtype
	options = getattr(field, "options", None) or ""
	edge = variant == "edge"
	if ftype == "Select":
		choices = [o for o in str(options).split("\n") if o.strip()]
		return (choices[-1] if edge else choices[rng.randrange(len(choices))]) if choices else None
	if ftype == "Link":
		return link_lookup(options, rng) if link_lookup and options else None
	if ftype in ("Check",):
		return 0 if edge else rng.randrange(2)
	if ftype in ("Int", "Long Int", "Rating"):
		return 0 if edge else rng.randrange(1, 100)
	if ftype in ("Float", "Currency", "Percent"):
		return 0.0 if edge else round(rng.uniform(1, 500), 2)
	if ftype == "Date":
		return (datetime(2026, 1, 1) + timedelta(days=rng.randrange(0, 365))).date().isoformat()
	if ftype == "Datetime":
		return (datetime(2026, 1, 1) + timedelta(minutes=rng.randrange(0, 525600))).strftime(
			"%Y-%m-%d %H:%M:%S"
		)
	if ftype == "Time":
		return f"{rng.randrange(24):02d}:{rng.randrange(60):02d}:00"
	if ftype in ("Table", "Table MultiSelect"):
		return []
	if ftype == "Phone":
		return f"+1555{rng.randrange(1000000, 9999999)}"
	if kind_of(ftype) == "text":
		if edge:
			return ("x" * 200)[:200]
		name = str(field.fieldname)
		if "email" in name:
			return f"sample{rng.randrange(100)}@example.com"
		return f"Sample {name.replace('_', ' ')} {rng.randrange(1, 100)}"
	return None


def doc_event_payload(
	doctype: str, fields, event: str, rng: random.Random, variant: str, link_lookup=None
) -> dict:
	"""A doc-event payload: the document's fields plus the ``_trigger`` block the real trigger adds."""
	out: dict = {}
	for field in list(fields)[:MAX_FIELDS]:
		if field.fieldtype in SKIPPED or getattr(field, "hidden", 0) or getattr(field, "read_only", 0):
			continue
		if variant == "minimal" and not getattr(field, "reqd", 0):
			continue
		value = synthesize_value(field, rng, variant, link_lookup)
		if value is not None:
			out[field.fieldname] = value
	out["name"] = f"TEST-{doctype.upper().replace(' ', '')[:12]}-{rng.randrange(1, 9999):04d}"
	out["doctype"] = doctype
	out["_trigger"] = {
		"doctype": doctype,
		"docname": out["name"],
		"event": event or "after_insert",
		"owner": "test@example.com",
	}
	return out


def build_payloads(
	graph: dict, flow_id: str, count: int = DEFAULT_SCENARIOS, fields_for=None, link_lookup=None
) -> dict:
	"""``{trigger_node_id, trigger_type, scenarios:[{name, payload}]}`` for the flow's first trigger. Pure and deterministic."""
	count = max(1, min(int(count or DEFAULT_SCENARIOS), MAX_SCENARIOS))
	nodes = [n for n in (graph or {}).get("nodes") or [] if isinstance(n, dict)]
	triggers = [n for n in nodes if str(n.get("type", "")).startswith("trigger.")]
	# The empty placeholder trigger a new draft starts with is only used when nothing else is set.
	trigger = next(
		(n for n in triggers if n.get("type") != "trigger.unset"), triggers[0] if triggers else None
	)
	if trigger is None:
		return {
			"trigger_node_id": None,
			"trigger_type": None,
			"scenarios": [{"name": _scenario_label(0), "payload": {}}],
		}
	ttype, config = trigger["type"], trigger.get("config") if isinstance(trigger.get("config"), dict) else {}
	scenarios = []
	for i in range(count):
		variant, rng = _scenario_label(i), _rng(flow_id, i, trigger.get("id", ""))
		scenarios.append(
			{
				"name": variant,
				"payload": _payload_for(trigger, ttype, config, i, variant, rng, fields_for, link_lookup),
			}
		)
	return {"trigger_node_id": trigger.get("id"), "trigger_type": ttype, "scenarios": scenarios}


def _payload_for(trigger, ttype, config, index, variant, rng, fields_for, link_lookup) -> dict:
	if ttype == "trigger.doc-event":
		doctype = config.get("doctype")
		fields = fields_for(doctype) if fields_for and doctype else []
		return doc_event_payload(
			doctype or "Document", fields, config.get("event"), rng, variant, link_lookup
		)
	if ttype == "trigger.schedule":
		fired = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc) + timedelta(days=index)
		return {
			"scheduled_for": fired.isoformat(),
			"trigger_node": trigger.get("id"),
			"cron": config.get("cron", ""),
		}
	if ttype == "trigger.webhook":
		from huf.ai.flow.support.trigger_sample import redact_sample

		sample = trigger.get("_sample")
		return redact_sample(sample) if isinstance(sample, dict) and variant != "minimal" else {}
	return {}


# --------------------------------------------------------------------------- tool layer helpers


def generate_payloads(flow_doc, graph: dict, count: int = DEFAULT_SCENARIOS) -> dict:
	"""Payload scenarios for a flow the caller can already read. Links are only picked from records the caller may read."""

	def fields_for(doctype):
		if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
			return []
		return frappe.get_meta(doctype).fields

	def link_lookup(doctype, rng):
		if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
			return None
		rows = frappe.get_list(doctype, pluck="name", order_by="name asc", limit_page_length=5)
		return rows[rng.randrange(len(rows))] if rows else None

	result = build_payloads(graph, flow_doc.name, count, fields_for, link_lookup)
	for scenario in result["scenarios"]:
		scenario["payload"] = _bounded(scenario["payload"])
	return {"ok": True, "flow_id": flow_doc.name, **result}


def _bounded(value):
	"""``value`` unless it is over the byte cap, then a trimmed copy."""
	from huf.ai.flow.support.trigger_sample import redact_sample

	return (
		value if len(json.dumps(value, default=str).encode()) <= MAX_PAYLOAD_BYTES else redact_sample(value)
	)


def _rate_limit() -> int:
	try:
		return max(1, int(frappe.conf.get(RATE_LIMIT_KEY) or DEFAULT_RATE_LIMIT))
	except (TypeError, ValueError):
		return DEFAULT_RATE_LIMIT


def check_rate_limit(user: str | None = None) -> None:
	"""At most N test runs per user per hour, counted from stored runs (so a new conversation does not reset it)."""
	user = user or frappe.session.user
	since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-RATE_WINDOW_HOURS)
	used = frappe.db.count(
		"Agent Flow Run", {"owner": user, "run_mode": STORED_TEST, "creation": [">", since]}
	)
	if used >= _rate_limit():
		frappe.throw(_("Too many test runs this hour. Try again later."), frappe.RateLimitExceededError)


def parse_payload(payload) -> dict:
	if payload is None or payload == "":
		return {}
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except (json.JSONDecodeError, TypeError):
			frappe.throw(_("payload must be a JSON object"), frappe.ValidationError)
	if not isinstance(payload, dict):
		frappe.throw(_("payload must be a JSON object"), frappe.ValidationError)
	if len(json.dumps(payload, default=str).encode()) > MAX_PAYLOAD_BYTES:
		frappe.throw(_("payload is too large"), frappe.ValidationError)
	return payload


def preview(value):
	"""A short, secret-free, PII-masked preview of a node output."""
	from huf.ai.flow.support.pii import mask_for_view
	from huf.ai.flow.support.trigger_sample import redact_sample

	safe = redact_sample(mask_for_view(value))
	text = json.dumps(safe, default=str) if not isinstance(safe, str) else safe
	return text if len(text) <= MAX_PREVIEW_CHARS else text[: MAX_PREVIEW_CHARS - 3] + "..."


def trace_nodes(graph: dict, run: dict) -> list[dict]:
	"""Per-node rows from a ``get_flow_run`` result: ``{id, label, status, effect, simulated, output_preview, error}``."""
	from huf.ai.flow.testrun.step_test import describe_step

	ctx = run.get("context_json") if isinstance(run.get("context_json"), dict) else {}
	outputs = ctx.get("__node_outputs__") if isinstance(ctx.get("__node_outputs__"), dict) else {}
	labels = run.get("node_labels") or {}
	rows = []
	for node in [n for n in (graph or {}).get("nodes") or [] if isinstance(n, dict)][:MAX_TRACE_NODES]:
		nid = node.get("id")
		if nid not in outputs and nid != run.get("current_node_id"):
			continue
		out = outputs.get(nid)
		info = describe_step(node)
		is_map = isinstance(out, dict)
		status = (out.get("status") if is_map else None) or (
			"success" if nid in outputs else run.get("status")
		)
		simulated = bool(is_map and out.get("simulated")) or bool(info["simulated"] and nid in outputs)
		error = out.get("error") if is_map else None
		rows.append(
			{
				"id": nid,
				"label": labels.get(nid) or nid,
				"status": status,
				"effect": info["effect"],
				"simulated": simulated,
				"output_preview": preview(out) if nid in outputs else None,
				"error": preview(error) if error else None,
			}
		)
	return rows


def dry_run(flow_doc, graph: dict, payload, wait: bool = True) -> dict:
	"""Run ``flow_doc`` in TEST mode and return the redacted trace. Never real, never touches ``live_send``."""
	from huf.ai.flow.api import get_flow_run, run_flow
	from huf.ai.flow.app_scope.api_guards import guard_flow
	from huf.ai.tools.hub.flow_builder import build_validation_report

	guard_flow(flow_doc.name, "test")
	payload = parse_payload(payload)
	report = build_validation_report(flow_doc, graph, "publish")
	blocking = (report.get("errors") or []) + (report.get("issues") or [])
	if blocking:
		return {
			"ok": False,
			"status": "not_runnable",
			"message": "Finish the flow before running it.",
			"errors": blocking[:20],
		}
	check_rate_limit()
	started = run_flow(flow_doc.name, payload, mode="test")
	run_id = started["flow_run_id"]
	run = get_flow_run(run_id)
	deadline = time.monotonic() + (WAIT_SECONDS if wait else 0)
	while wait and not _settled(run.get("status")) and time.monotonic() < deadline:
		time.sleep(POLL_SECONDS)
		run = get_flow_run(run_id)
	if (
		str(run.get("run_mode") or "") != STORED_TEST
	):  # defence in depth: never report a real run as a dry run
		frappe.throw(_("The run was not a test run."), frappe.ValidationError)
	return {
		"ok": run.get("status") != "Failed",
		"flow_run_id": run_id,
		"status": run.get("status"),
		"run_mode": "test",
		"nodes": trace_nodes(graph, run),
		"waiting_for": _waiting(run),
		"error": preview(run["last_error"]) if run.get("last_error") else None,
		"note": "Test run: sends and changes were simulated. Reads used real data under your permissions.",
	}


def _waiting(run: dict):
	"""What a paused test run waits for (for example an approval), trimmed and redacted. Never approved here."""
	from huf.ai.flow.support.trigger_sample import redact_sample

	waiting = run.get("waiting")
	if not str(run.get("status") or "").startswith("Waiting") or not waiting:
		return None
	return redact_sample(waiting)
