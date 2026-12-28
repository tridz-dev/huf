"""Flow trigger dispatch: webhook matching, schedule (cron) and doc-event runs.

Source of truth for trigger config is ``docs/flow/FIELD_CONTRACT.md`` / ``graph_ir.schema.json``:

* ``trigger.webhook``   ``{method: GET|POST, secret}``
* ``trigger.schedule``  ``{cron, time_zone?}`` 5-part cron, evaluated in ``time_zone`` (default: the site time zone)
* ``trigger.doc-event`` ``{doctype, event}``  event in ``DOC_EVENT_MAP``

Everything here is dispatch only. The run itself is created and executed by the engine
(``create_flow_run`` / ``run_flow``); ``start_flow_run`` is the single adapter onto it.

The functions that need no database (``match_webhook_trigger``, ``cron_is_due``,
``trigger_nodes``, ``build_doc_event_index``) are pure and unit tested without a bench.
"""

from __future__ import annotations

import hmac
import json
from datetime import datetime, timedelta, timezone

import frappe

from huf.ai.flow.catalog.data_tables import is_data_table_doctype
from huf.ai.flow.catalog.links import LINK_KEY, linked_values
from huf.ai.flow.engine_parts import lineage
from huf.ai.flow.catalog.doc_changes import change_info, doc_changes, index_entry, watched_change
from huf.ai.flow.support.pii import log_flow_error
from huf.ai.flow.catalog.trigger_cron import cron_is_due, latest_due_minute  # noqa: F401

WEBHOOK_TYPE = "trigger.webhook"
SCHEDULE_TYPE = "trigger.schedule"
DOC_EVENT_TYPE = "trigger.doc-event"

MIN_SECRET_LENGTH = 32

# Schema event enum (graph_ir.schema.json TriggerDocEventNode.config.event) -> the Frappe
# doc_events method name that fires it. Identical names today; the map is explicit so the
# schema enum and the hook wiring in hooks.py can never drift silently (see tests).
DOC_EVENT_MAP = {
	"after_insert": "after_insert",
	"on_update": "on_update",
	"on_submit": "on_submit",
	"on_cancel": "on_cancel",
	"on_trash": "on_trash",
}

# Doctypes whose events must never start a flow: Huf's own bookkeeping (a flow reacting to
# the rows its own run writes would loop). Everything in the "Huf" module is skipped too.
RECURSION_SKIP_DOCTYPES = frozenset(
	{
		"Agent Flow Run",
		"Flow Definition",
		"Agent Run",
		"Agent Run Event",
		"Agent Conversation",
		"Agent Message",
		"Error Log",
		"Comment",
		"Version",
		"Activity Log",
		"Access Log",
		"Scheduled Job Log",
		"Email Queue",
	}
)
HUF_MODULE = "Huf"

DOC_EVENT_CACHE_KEY = "huf:flow_doc_event_index"
DOC_EVENT_CACHE_TTL = 300


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def parse_definition(definition_json) -> dict:
	if isinstance(definition_json, dict):
		return definition_json
	try:
		parsed = json.loads(definition_json or "{}")
	except (TypeError, ValueError):
		return {}
	return parsed if isinstance(parsed, dict) else {}


def trigger_nodes(defn: dict, node_type: str) -> list[dict]:
	"""Trigger nodes of ``node_type`` that are entry points of the graph (``entry`` is an id or a list)."""
	entry = defn.get("entry")
	entry_ids = set(entry) if isinstance(entry, list) else {entry}
	return [
		n
		for n in defn.get("nodes", []) or []
		if isinstance(n, dict) and n.get("type") == node_type and n.get("id") in entry_ids
	]


def match_webhook_trigger(defn: dict, presented_secret: str | None, method: str | None):
	"""Find the ``trigger.webhook`` node a request is allowed to start.

	Returns ``(node, reason)``; ``node`` is None on rejection and ``reason`` is one of
	``no_trigger`` / ``bad_secret`` / ``bad_method`` (``ok`` on success). Fails closed:
	a node with a missing or too-short secret never matches. The method is only checked after the
	secret matched, so an unauthenticated caller cannot probe a flow's configured method.
	``method=None`` means "not an HTTP request" (direct Python call) and skips the method check.
	"""
	nodes = trigger_nodes(defn, WEBHOOK_TYPE)
	if not nodes:
		return None, "no_trigger"

	presented = str(presented_secret or "").encode()
	matched = None
	for node in nodes:
		expected = (node.get("config") or {}).get("secret")
		if not isinstance(expected, str) or len(expected) < MIN_SECRET_LENGTH:
			continue
		# Evaluate every node (no early exit) so timing does not reveal which one matched.
		if hmac.compare_digest(presented, expected.encode()) and matched is None:
			matched = node
	if matched is None:
		return None, "bad_secret"

	if method is not None:
		configured = str((matched.get("config") or {}).get("method") or "").upper()
		if configured not in ("GET", "POST") or str(method).upper() != configured:
			return None, "bad_method"
	return matched, "ok"


def build_doc_event_index(rows) -> dict:
	"""``rows`` = iterable of ``(flow_id, owner, definition)`` -> ``{doctype: {frappe_event: [entry]}}``.

	Each entry is ``{"flow", "owner", "node"}`` (+ ``changed_fields``). Unknown events, malformed nodes: dropped.
	"""
	index: dict = {}
	for flow_id, owner, defn in rows:
		for node in trigger_nodes(defn, DOC_EVENT_TYPE):
			config = node.get("config") or {}
			doctype = config.get("doctype")
			frappe_event = DOC_EVENT_MAP.get(config.get("event"))
			if not doctype or not frappe_event:
				continue
			entry = index_entry(flow_id, owner, node, frappe_event)
			index.setdefault(doctype, {}).setdefault(frappe_event, []).append(entry)
	return index


def is_recursion_skipped(doctype: str, module: str | None = None) -> bool:
	return doctype in RECURSION_SKIP_DOCTYPES or (module == HUF_MODULE and not is_data_table_doctype(doctype))


# ---------------------------------------------------------------------------
# Engine adapter
# ---------------------------------------------------------------------------


def start_flow_run(
	flow_id: str,
	payload: dict,
	trigger_type: str,
	trigger_node_id: str | None = None,
	user: str | None = None,
	enqueue: bool = True,
	commit_first: bool = False,
):
	"""Create a Flow Run and run it (queued by default). The only place that talks to the engine.

	The row is created for the trusted dispatcher (activation of the flow by its owner already
	authorised the trigger); execution identity is ``user``. When the graph has several triggers the
	run starts at the one that fired (``trigger_node_id``). The trigger's entry policy may instead resume the member's
	waiting run (that run is returned) or skip the start (``None``).
	"""
	from huf.ai.flow import engine
	from huf.ai.flow.runs import entry

	prev_user = frappe.session.user
	prev_origin = getattr(frappe.flags, "huf_flow_run_origin", False)
	if user:
		frappe.set_user(user)
	try:
		return _start_flow_run_as_current_user(
			flow_id, payload, trigger_type, trigger_node_id, enqueue, commit_first, entry, engine
		)
	finally:
		# A queued run keeps the identity captured at enqueue time; an inline run must hand the
		# calling process back to whoever called it.
		if user and not enqueue:
			frappe.set_user(prev_user)
			frappe.flags.huf_flow_run_origin = prev_origin


def _start_flow_run_as_current_user(
	flow_id, payload, trigger_type, trigger_node_id, enqueue, commit_first, entry, engine
):
	if trigger_node_id:
		early = entry.apply_entry_policy(flow_id, trigger_node_id, trigger_type, payload)
		if early == "skip":
			return None
		if early:
			return frappe.get_doc("Agent Flow Run", early)
	flow_run = engine.create_flow_run(
		flow_id=flow_id, payload=payload, trigger_type=trigger_type, ignore_permissions=True
	)
	if trigger_node_id and flow_run.current_node_id != trigger_node_id:
		flow_run.db_set("current_node_id", trigger_node_id)
	if enqueue:
		if commit_first:
			# GET requests are not committed by Frappe, so the new run (and the worker's view of it)
			# would be rolled back; commit before the job can look for it.
			frappe.db.commit()  # nosemgrep
		frappe.enqueue("huf.ai.flow.engine.run_flow", queue="default", flow_run_name=flow_run.name)
	else:
		engine.run_flow(flow_run.name)
	return flow_run


def run_trigger_job(flow_id: str, payload: dict, trigger_type: str, trigger_node_id: str, run_as: str):
	"""Background job: start (and run) one triggered flow as ``run_as``.

	The flow may have been paused or deleted between the trigger and this job running: then nothing starts.
	"""
	if frappe.db.get_value("Flow Definition", flow_id, "status") != "Active":
		return
	if frappe.db.get_value("User", run_as, "enabled") in (0, None) or run_as == "Guest":
		frappe.logger("huf").warning(
			"Flow trigger skipped: %s cannot run %s (disabled or Guest user)", run_as, flow_id
		)
		return
	prev_user = frappe.session.user
	prev_origin = getattr(frappe.flags, "huf_flow_run_origin", False)
	frappe.set_user(run_as)
	frappe.flags.huf_flow_run_origin = True  # docs written by this run must not re-trigger flows
	try:
		start_flow_run(flow_id, payload, trigger_type, trigger_node_id, user=run_as, enqueue=False)
	finally:
		frappe.set_user(prev_user)
		frappe.flags.huf_flow_run_origin = prev_origin


# ---------------------------------------------------------------------------
# Active flow lookup
# ---------------------------------------------------------------------------


def _active_flows_with(trigger_type: str):
	rows = frappe.get_all(
		"Flow Definition",
		filters={"status": "Active", "definition_json": ["like", f"%{trigger_type}%"]},
		fields=["name", "owner", "definition_json"],
	)
	for row in rows:
		yield row["name"], row["owner"], parse_definition(row["definition_json"])


# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------


def _already_fired(flow_id: str, node_id: str, scheduled_for: str) -> bool:
	"""Durable once-per-minute marker: the Flow Run created for that (node, minute) is the record."""
	return bool(
		frappe.db.exists(
			"Agent Flow Run",
			[
				["flow_definition", "=", flow_id],
				["trigger_type", "=", "Schedule"],
				["trigger_payload", "like", f'%"trigger_node": "{node_id}"%'],
				["trigger_payload", "like", f'%"scheduled_for": "{scheduled_for}"%'],
			],
		)
	)


def run_due_schedule_flows(now: datetime | None = None) -> list[str]:
	"""Scheduler entry (every minute): start every Active flow whose ``trigger.schedule`` cron is due.

	Once per (flow, trigger node, due minute): a cache lock guards concurrent scheduler ticks and the
	Flow Run created for that minute is the durable marker (survives cache flush). A due minute is
	caught up if it fell inside the last scheduler tick window; older missed minutes (scheduler down)
	are not replayed.
	"""
	from frappe.utils import now_datetime
	from frappe.utils.scheduler import get_scheduler_tick

	from huf.ai.flow.support.schedule_rules import minute_in_zone

	minute = (now or now_datetime()).replace(second=0, microsecond=0)
	# look back one tick (plus a minute of slack for a late tick); the Flow Run per (node, minute) dedups
	window = get_scheduler_tick() + 60
	started: list[str] = []

	for flow_id, owner, defn in _active_flows_with(SCHEDULE_TYPE):
		for node in trigger_nodes(defn, SCHEDULE_TYPE):
			cron = (node.get("config") or {}).get("cron")
			try:
				# The cron is read on the clock of the zone chosen in the editor (the site zone when none was chosen).
				due = latest_due_minute(cron, minute_in_zone(minute, (node.get("config") or {}).get("time_zone")), window)
				if due is None:
					continue
				scheduled_for = due.strftime("%Y-%m-%d %H:%M:%S")
				if _already_fired(flow_id, node["id"], scheduled_for):
					continue
				lock_key = f"huf:flow_schedule:{flow_id}:{node['id']}:{scheduled_for}"
				if frappe.cache().get_value(lock_key):
					continue
				frappe.cache().set_value(lock_key, 1, expires_in_sec=120)
				frappe.enqueue(
					"huf.ai.flow.triggers.run_trigger_job",
					queue="default",
					flow_id=flow_id,
					payload={"scheduled_for": scheduled_for, "trigger_node": node["id"], "cron": cron},
					trigger_type="Schedule",
					trigger_node_id=node["id"],
					run_as=owner,
				)
				started.append(flow_id)
			except Exception:
				log_flow_error(frappe.get_traceback(), f"Flow schedule dispatch: {flow_id}")
	return started


def due_approval_run_names(rows, now) -> list[str]:
	"""Names of Waiting Approval rows (``{"name", "waiting"}``) whose ``waiting.timeout_at`` has passed."""
	from huf.ai.flow.engine import approval_expired

	due = []
	for row in rows:
		try:
			waiting = json.loads(row.get("waiting") or "{}")
		except (TypeError, ValueError):
			continue
		if isinstance(waiting, dict) and approval_expired(waiting, now):
			due.append(row["name"])
	return due


def expire_due_approvals(now: datetime | None = None, enqueue: bool = False) -> list[str]:
	"""Apply ``timeout_next`` (or fail) for every approval past its ``timeout_at``.

	Scheduler entry (every minute, runs the continuation inline) and the lazy path every read of an
	approval-waiting run takes (``enqueue=True``: the continuation goes to a worker).
	"""
	from frappe.utils import now_datetime

	from huf.ai.flow.engine import expire_approval

	now = now or now_datetime()
	rows = frappe.get_all(
		"Agent Flow Run",
		filters={"status": "Waiting Approval", "waiting": ["like", "%timeout_at%"]},
		fields=["name", "waiting"],
		limit_page_length=500,
	)
	expired: list[str] = []
	for name in due_approval_run_names(rows, now):
		try:
			if expire_approval(name, now, enqueue=enqueue):
				expired.append(name)
		except Exception:
			log_flow_error(frappe.get_traceback(), f"Flow approval expiry: {name}")
	return expired


# ---------------------------------------------------------------------------
# Doc event
# ---------------------------------------------------------------------------


def get_doc_event_index() -> dict:
	cached = frappe.cache().get_value(DOC_EVENT_CACHE_KEY)
	if cached is not None:
		return cached if isinstance(cached, dict) else json.loads(cached)
	index = build_doc_event_index(_active_flows_with(DOC_EVENT_TYPE))
	frappe.cache().set_value(DOC_EVENT_CACHE_KEY, json.dumps(index), expires_in_sec=DOC_EVENT_CACHE_TTL)
	return index


def clear_trigger_cache(doc=None, method=None):
	"""Drop the doctype -> flows lookup.

	Hooked on Flow Definition save / trash / publish / unpublish, and on User and Has Role changes
	(an owner who is disabled or loses a role must stop triggering flows at once, not after the
	cache expires).
	"""
	frappe.cache().delete_value(DOC_EVENT_CACHE_KEY)


#: Field types never copied into a flow's payload, whoever may read them.
PAYLOAD_STRIPPED_FIELDTYPES = frozenset({"Password"})
_TABLE_FIELDTYPES = frozenset({"Table", "Table MultiSelect"})


def _filter_payload_row(row: dict, doctype: str, owner: str, parenttype: str | None = None) -> dict:
	"""One document (or child row) as a dict, minus what ``owner`` may not read at their permission level.

	Standard columns (name, owner, creation, docstatus ...) are kept; in-memory ``__`` markers are dropped. A field is dropped when it is a
	Password field or its permission level is not one the owner can read; table fields are filtered
	row by row against the child doctype.
	"""
	meta = frappe.get_meta(doctype)
	readable_levels = meta.get_permlevel_access("read", parenttype, user=owner)
	fields = {df.fieldname: df for df in meta.fields}
	out: dict = {}
	for key, value in row.items():
		if key.startswith("__"):
			continue  # in-memory markers (``__unsaved``), not document data
		df = fields.get(key)
		if df is None:
			out[key] = value
			continue
		if df.fieldtype in PAYLOAD_STRIPPED_FIELDTYPES or (df.permlevel or 0) not in readable_levels:
			continue
		if df.fieldtype in _TABLE_FIELDTYPES and isinstance(value, list) and df.options:
			value = [
				_filter_payload_row(child, df.options, owner, doctype) if isinstance(child, dict) else child
				for child in value
			]
		out[key] = value
	return out


def build_doc_event_payload(doc, owner: str, event: str | None = None, changes=None) -> dict:
	"""The payload a doc-event flow run starts with: the document as ``owner`` may read it.

	``_trigger`` carries what happened (doctype, docname, event, owner, timestamp), kept apart from the
	document's own fields so it can never overwrite one; on ``on_update`` also what changed (catalog/doc_changes).

	The run executes as the flow owner, so it must never see more than that user could open on screen:
	fields above the owner's permission level and Password fields are removed (also in child rows).
	"""
	data = json.loads(frappe.as_json(doc.as_dict()))
	payload = _filter_payload_row(data, doc.doctype, owner)
	links = linked_values(doc, owner, _filter_payload_row)
	if links:
		payload[LINK_KEY] = links
	payload["_trigger"] = {
		"doctype": doc.doctype,
		"docname": doc.name,
		"event": event,
		"owner": owner,
		"timestamp": datetime.now(timezone.utc).isoformat(),
		**({"origin": found} if (found := lineage.origin()) else {}),  # the gateway this journey descends from (Q-54)
	}
	if event == "on_update":
		payload["_trigger"].update(change_info(changes or doc_changes(doc, owner, _filter_payload_row)))
	return payload


def _skip_context() -> bool:
	flags = ("in_install", "in_migrate", "in_patch", "in_import", "huf_flow_run_origin")
	return any(getattr(frappe.flags, flag, False) for flag in flags)


def run_doc_event_flows(doc, method=None, *args, **kwargs):
	"""doc_events ``"*"`` hook: enqueue every Active flow with a matching ``trigger.doc-event``.

	Cheap on the hot path: one cached dict lookup by doctype. Matching flows are enqueued (never run
	inline) after commit, as the flow owner, only if the owner may read the document.
	"""
	if _skip_context() or method not in DOC_EVENT_MAP.values():
		return
	doctype = doc.doctype
	by_event = get_doc_event_index().get(doctype)
	if not by_event or method not in by_event:
		return
	if is_recursion_skipped(doctype, frappe.get_meta(doctype).module):
		return

	from huf.ai.flow.publish_guard import owner_may_fire_doc_event

	for entry in by_event[method]:
		owner = entry["owner"]
		try:
			if not frappe.db.get_value("User", owner, "enabled"):
				continue
			# A document-event flow reads documents on the owner's behalf: it only fires while the owner
			# may still publish such flows.
			if not owner_may_fire_doc_event(owner, doctype):
				continue
			if not frappe.has_permission(doctype, "read", doc=doc, user=owner):
				continue
			changes = doc_changes(doc, owner, _filter_payload_row) if method == "on_update" else None
			if changes and not watched_change(entry, changes[0]):
				continue  # none of the fields this trigger watches changed: no run
			payload = build_doc_event_payload(doc, owner, method, changes)
			frappe.enqueue(
				"huf.ai.flow.triggers.run_trigger_job",
				queue="default",
				enqueue_after_commit=True,
				flow_id=entry["flow"],
				payload=payload,
				trigger_type="Doc Event",
				trigger_node_id=entry["node"],
				run_as=owner,
			)
		except Exception:
			log_flow_error(frappe.get_traceback(), f"Flow doc-event dispatch: {entry['flow']}")
