"""Flow publication history: snapshot on publish, list / read / diff, safe rollback, retention.

A Flow Version is written (never changed) every time a flow is published. Rolling back adds a NEW version
copied from an old one and publishes it through the same checks as ``publish_flow``; history is never rewritten.
Runs already in progress keep the definition they pinned when they started and are not touched.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.flow.support.redact import drop_webhook_secrets
from huf.ai.flow.versions.diff import diff_graphs
from huf.huf.doctype.flow_version.flow_version import DELETE_FLAG

DOCTYPE = "Flow Version"
#: Above this many versions a flow logs a warning when retention is not configured.
SOFT_CAP = 200
#: ``site_config`` key: keep only this many newest versions (unset / 0 = keep all).
RETENTION_CONF = "huf_flow_version_retention"
LIST_FIELDS = [
	"name", "flow", "version_number", "source", "rolled_back_from", "fingerprint",
	"node_count", "published_by", "published_at", "note",
]


# --- pure helpers ---------------------------------------------------------------------------------------------


def parse_graph(raw) -> dict:
	try:
		graph = json.loads(raw) if isinstance(raw, str) else raw
	except (json.JSONDecodeError, TypeError):
		graph = None
	if not isinstance(graph, dict):
		frappe.throw(_("The flow definition is not valid JSON."))
	return graph


def graph_fingerprint(graph: dict) -> str:
	from huf.ai.graph.executor import PinnedVersion

	return PinnedVersion.pin(graph).fingerprint


def snapshot_graph(graph: dict) -> dict:
	"""What is stored: the definition without webhook secrets and pinned samples; asserts nothing secret is left."""
	stripped = drop_webhook_secrets(graph)
	for node in stripped.get("nodes") or []:
		config = node.get("config") if isinstance(node, dict) else None
		if isinstance(config, dict) and node.get("type") == "trigger.webhook" and config.get("secret"):
			frappe.throw(_("A flow snapshot must not contain a secret."))
	return stripped


def restore_secrets(snapshot: dict, current: dict | None) -> dict:
	"""A copy of ``snapshot`` where each webhook step takes the secret the flow's current step of the same id holds."""
	graph = json.loads(json.dumps(snapshot))
	live = {
		n.get("id"): n.get("config") or {}
		for n in ((current or {}).get("nodes") or [])
		if isinstance(n, dict) and n.get("type") == "trigger.webhook"
	}
	for node in graph.get("nodes") or []:
		if isinstance(node, dict) and node.get("type") == "trigger.webhook" and isinstance(node.get("config"), dict):
			secret = (live.get(node.get("id")) or {}).get("secret")
			if secret and not node["config"].get("secret"):
				node["config"]["secret"] = secret
	return graph


# --- reads ----------------------------------------------------------------------------------------------------


def _require_read(flow_id: str) -> None:
	from huf.ai.flow.app_scope.api_guards import guard_flow

	guard_flow(flow_id, "view")
	if not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	if not frappe.has_permission("Flow Definition", "read", doc=flow_id):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def list_versions(flow_id: str, limit: int = 50, start: int = 0) -> list[dict]:
	_require_read(flow_id)
	return frappe.get_all(
		DOCTYPE, filters={"flow": flow_id}, fields=LIST_FIELDS, order_by="version_number desc",
		limit_start=max(int(start), 0), limit_page_length=min(max(int(limit), 1), 200),
	)


def _row(flow_id: str, version_number: int):
	name = frappe.db.get_value(DOCTYPE, {"flow": flow_id, "version_number": int(version_number)})
	if not name:
		frappe.throw(_("Version {0} of flow {1} was not found").format(version_number, flow_id), frappe.DoesNotExistError)
	return frappe.get_doc(DOCTYPE, name)


def get_version(flow_id: str, version_number: int) -> dict:
	_require_read(flow_id)
	doc = _row(flow_id, version_number)
	out = {f: doc.get(f) for f in LIST_FIELDS}
	out["definition_json"] = parse_graph(doc.definition_json)
	return out


def _graph_for(flow_id: str, ref) -> dict:
	if ref in ("current", None, ""):
		return snapshot_graph(parse_graph(frappe.db.get_value("Flow Definition", flow_id, "definition_json")))
	return parse_graph(_row(flow_id, int(ref)).definition_json)


def diff_versions(flow_id: str, from_version, to_version="current") -> dict:
	"""Diff two versions; either side may be ``"current"`` (the flow as stored now, secrets left out)."""
	_require_read(flow_id)
	result = diff_graphs(_graph_for(flow_id, from_version), _graph_for(flow_id, to_version))
	return {"flow_id": flow_id, "from": from_version, "to": to_version, **result}


# --- writes ---------------------------------------------------------------------------------------------------


def _latest(flow_id: str) -> dict | None:
	rows = frappe.get_all(
		DOCTYPE, filters={"flow": flow_id}, fields=["name", "version_number", "fingerprint"],
		order_by="version_number desc", limit_page_length=1,
	)
	return rows[0] if rows else None


def record_publication(
	flow_id: str, note: str | None = None, source: str = "publish", rolled_back_from: int | None = None
) -> dict:
	"""Snapshot the flow as it is stored now. Skipped (``deduped``) when the newest version has the same content."""
	# Serialise concurrent publishes of one flow so version numbers stay gapless and unique.
	frappe.db.sql("select name from `tabFlow Definition` where name=%s for update", (flow_id,))
	graph = parse_graph(frappe.db.get_value("Flow Definition", flow_id, "definition_json"))
	fingerprint = graph_fingerprint(graph)
	latest = _latest(flow_id)
	if latest and latest["fingerprint"] == fingerprint:
		return {"name": latest["name"], "version_number": latest["version_number"], "deduped": True}
	number = (latest["version_number"] if latest else 0) + 1
	snap = snapshot_graph(graph)
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"flow": flow_id,
			"version_number": number,
			"source": source,
			"rolled_back_from": rolled_back_from,
			"fingerprint": fingerprint,
			"node_count": len(snap.get("nodes") or []),
			"published_by": frappe.session.user,
			"published_at": now_datetime(),
			"note": (note or "").strip()[:1000] or None,
			"definition_json": json.dumps(snap, sort_keys=True),
		}
	)
	doc.insert(ignore_permissions=True)
	_apply_retention(flow_id)
	return {"name": doc.name, "version_number": number, "deduped": False}


def _apply_retention(flow_id: str) -> None:
	keep = int(frappe.conf.get(RETENTION_CONF) or 0)
	total = frappe.db.count(DOCTYPE, {"flow": flow_id})
	if keep <= 0:
		if total > SOFT_CAP:
			frappe.logger("huf.flow_versions").warning(
				"Flow %s has %s versions (soft cap %s); set %s to prune", flow_id, total, SOFT_CAP, RETENTION_CONF
			)
		return
	if total <= keep:
		return
	rows = frappe.get_all(
		DOCTYPE, filters={"flow": flow_id}, pluck="name", order_by="version_number desc", limit_start=keep, limit_page_length=total
	)
	_delete_rows(rows)


def _delete_rows(names: list[str]) -> None:
	previous = frappe.flags.get(DELETE_FLAG)
	frappe.flags[DELETE_FLAG] = True
	try:
		for name in names:
			frappe.delete_doc(DOCTYPE, name, ignore_permissions=True, force=True)
	finally:
		frappe.flags[DELETE_FLAG] = previous


def delete_for_flow(flow_id: str) -> None:
	"""Remove a flow's whole history (when the flow itself is deleted)."""
	_delete_rows(frappe.get_all(DOCTYPE, filters={"flow": flow_id}, pluck="name"))


def check_rollback_capabilities(graph: dict, user: str | None = None) -> None:
	"""A snapshot with a code step needs ``flows.execute_code``; one with a document / web / chat step needs
	``flows.publish_sensitive``. Unlike a plain publish, "unchanged from the live version" is no excuse."""
	from huf.ai.flow.code_node import EXECUTE_CAPABILITY, code_nodes
	from huf.ai.flow.publish_guard import can_publish_sensitive, publish_denied_message, sensitive_labels
	from huf.permissions import has_capability

	user = user or frappe.session.user
	if code_nodes(graph) and not has_capability(user, EXECUTE_CAPABILITY):
		frappe.throw(
			_("This version has a step that runs code. You need the {0} capability to roll back to it.").format(EXECUTE_CAPABILITY),
			frappe.PermissionError,
		)
	labels = sensitive_labels(graph)
	if labels and not can_publish_sensitive(user):
		frappe.throw(publish_denied_message(labels), frappe.PermissionError)


def _writable_flow(flow_id: str):
	from huf.ai.flow.app_scope.api_guards import guard_huf_flow

	guard_huf_flow(flow_id)
	if not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	doc = frappe.get_doc("Flow Definition", flow_id)
	if not frappe.has_permission("Flow Definition", "write", doc=doc):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return doc


def rollback(flow_id: str, version_number: int, note: str | None = None) -> dict:
	"""Publish the definition of an earlier version as a NEW version (full publish validation re-runs)."""
	doc = _writable_flow(flow_id)
	snap = parse_graph(_row(flow_id, version_number).definition_json)
	graph = restore_secrets(snap, parse_graph(doc.definition_json))
	check_rollback_capabilities(graph)
	doc.definition_json = json.dumps(graph)
	doc.status = "Active"
	doc.save()  # the Flow Definition validators: activation rules, publish guard, preflight
	from huf.ai.flow.triggers import clear_trigger_cache

	clear_trigger_cache()
	recorded = record_publication(
		flow_id, note or _("Rolled back to version {0}").format(version_number), "rollback", int(version_number)
	)
	return {"flow_id": flow_id, "status": doc.status, "rolled_back_from": int(version_number), **recorded}


def restore_to_draft(flow_id: str, version_number: int) -> dict:
	"""Load an earlier version into the flow as an unpublished draft (the flow is unpublished; nothing is recorded)."""
	doc = _writable_flow(flow_id)
	snap = parse_graph(_row(flow_id, version_number).definition_json)
	doc.definition_json = json.dumps(restore_secrets(snap, parse_graph(doc.definition_json)))
	doc.status = "Draft"
	doc.save()
	from huf.ai.flow.triggers import clear_trigger_cache

	clear_trigger_cache()
	return {"flow_id": flow_id, "status": "Draft", "restored_from": int(version_number)}


def backfill_active_flows() -> int:
	"""Patch helper: a v1 snapshot for every Active flow that has no history yet. Idempotent."""
	created = 0
	for flow_id in frappe.get_all("Flow Definition", filters={"status": "Active"}, pluck="name"):
		if frappe.db.exists(DOCTYPE, {"flow": flow_id}):
			continue
		try:
			if not record_publication(flow_id, "Snapshot of the live version when history was introduced", "backfill")["deduped"]:
				created += 1
		except Exception:  # noqa: BLE001 - one bad flow must not stop the patch
			frappe.log_error(title=f"Flow Version backfill failed for {flow_id}")
	return created
