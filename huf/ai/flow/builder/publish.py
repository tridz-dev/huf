"""Approval-gated publishing of a flow from the Hub (T06-PR5).

``prepare_publish`` builds what a person reviews: the structured diff against the live version, the publish
validation report, the sensitive steps and a ``fingerprint`` of the exact definition. ``publish_approved``
runs only after the requesting user approved the parked ``publish_flow_draft`` call: it fails closed unless
a matching, single-use approval is executing, then re-checks everything at execution time.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _

from huf.ai.flow.builder import diff_fallback
from huf.ai.tools.hub import flow_guidance as guidance

TOOL_NAME = "publish_flow_draft"


# --- pure ----------------------------------------------------------------------------------------------------


def fingerprint(graph) -> str:
	"""SHA-256 of the canonical definition: any edit, however small, gives a new value."""
	blob = json.dumps(graph if isinstance(graph, dict) else {}, sort_keys=True, separators=(",", ":"), default=str)
	return hashlib.sha256(blob.encode()).hexdigest()


def _parse(raw) -> dict:
	try:
		graph = json.loads(raw) if isinstance(raw, str) and raw else raw
	except (TypeError, ValueError):
		graph = None
	return graph if isinstance(graph, dict) else {}


# --- reads ---------------------------------------------------------------------------------------------------


def _live_graph(flow_id: str) -> dict:
	"""The newest published version, or an empty graph when the flow was never published."""
	rows = frappe.get_all(
		"Flow Version", filters={"flow": flow_id}, fields=["definition_json"],
		order_by="version_number desc", limit_page_length=1,
	)
	return _parse(rows[0]["definition_json"]) if rows else {}


def _load(flow_id: str):
	from huf.ai.tools.hub.flow_builder import _readable_flow

	return _readable_flow(flow_id)


def _refuse_unpublishable(doc) -> None:
	if doc.get("owner_app"):
		frappe.throw(_("This flow belongs to an app and is published through the app."), frappe.ValidationError)
	if doc.status == "Archived":
		frappe.throw(_("An archived flow cannot be published."), frappe.ValidationError)


def prepare_publish(flow_id: str) -> dict:
	"""Review package for publishing ``flow_id``. Read-only."""
	from huf.ai.flow.publish_guard import sensitive_nodes
	from huf.ai.tools.hub.flow_builder import build_validation_report

	doc = _load(flow_id)
	graph = _parse(doc.definition_json)
	validation = build_validation_report(doc, graph, "publish")
	copy = guidance.copy_info(doc)
	notes = [copy.get("user_message")]
	if guidance.webhook_secret_missing(graph):
		notes.append(guidance.WEBHOOK_SECRET_MESSAGE)
	if copy:
		notes.append("Publishing this copy leaves the original running next to it; it does not replace it.")
	return guidance.message_first({
		**{k: v for k, v in copy.items() if k != "user_message"},
		"user_message": guidance.join_messages(*notes),
		"next_step": "Show the user this validation and the changes. Only if they agree, call publish_flow_draft with the flow_id (and this fingerprint, copied exactly); it asks them for approval.",
		"flow_id": doc.name,
		"status": doc.status,
		"already_active": doc.status == "Active",
		"publishable": doc.status == "Draft" and not doc.get("owner_app") and bool(validation.get("ok")),
		"diff": diff_fallback.diff_flow(_live_graph(doc.name), graph),
		"validation": validation,
		"sensitive": sensitive_nodes(graph),
		"dry_run_summary": None,
		"fingerprint": fingerprint(graph),
	})


# --- execution -----------------------------------------------------------------------------------------------


def _assert_approved(flow_id: str, fp: str) -> None:
	"""Fail closed unless the session user holds an executing approval bound to exactly these arguments."""
	from huf.ai import tool_confirmation as tc

	if not tc.has_executing_approval(TOOL_NAME, {"flow_id": flow_id, "fingerprint": fp}, frappe.session.user):
		frappe.throw(
			_("Publishing needs your approval of this exact version of the flow."), frappe.PermissionError
		)


def publish_approved(flow_id: str, fp: str) -> dict:
	"""Publish after approval. Re-checks approval, status, definition, permissions and validation now."""
	from huf.ai.flow import api, publish_guard
	from huf.ai.flow.versions.service import record_publication
	from huf.ai.graph.validation.flow_validation import MODE_PUBLISH, validate_flow

	if not flow_id or not fp:
		frappe.throw(_("flow_id and fingerprint are required"), frappe.ValidationError)
	_assert_approved(flow_id, fp)
	doc = _load(flow_id)
	_refuse_unpublishable(doc)
	if doc.status == "Active":
		return {"flow_id": doc.name, "status": "Active", "published": False, "noop": True}
	graph = _parse(doc.definition_json)
	if fingerprint(graph) != fp:
		from huf.ai.tool_confirmation.flow_publish import changed_words

		frappe.throw(
			_("The flow changed after the approval was requested, so it was NOT published. {0} Preview it again and ask for a new approval.").format(
				changed_words(doc.name, fp, graph)
			),
			frappe.ValidationError,
		)
	publish_guard.check_can_publish(graph, None, frappe.session.user)
	publish_guard.check_preflight(graph, doc.name)
	result = validate_flow(graph, MODE_PUBLISH, check_people=False, flow_id=doc.name)
	if result.errors:
		frappe.throw(
			_("The flow has problems that block publishing: {0}").format(", ".join(e.code for e in result.errors)),
			frappe.ValidationError,
		)
	status = api._set_flow_status(doc.name, "Active")
	version = record_publication(doc.name, "Published from the Hub after approval")
	result = {**status, "published": True, "version_number": version["version_number"]}
	copy = guidance.copy_info(doc)
	if copy:
		result.update({k: v for k, v in copy.items() if k != "user_message"})
		result["user_message"] = (
			f"Published. This copy is now Active as its own flow. The original ({copy['original_flow_id']}) was not "
			"changed or stopped and is still Active, so both run until you unpublish or archive the original."
		)
	return result
