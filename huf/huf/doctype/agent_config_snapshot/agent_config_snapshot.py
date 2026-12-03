"""Agent Config Snapshot: immutable, hashed copy of an Agent's configuration (T04-PR9a).

Publishing only exists for agents with ``publication_mode = "gated"``; for every other agent (the default
``off``) nothing here runs and agent edits keep taking effect immediately.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

# Fields that are bookkeeping, not configuration: excluded from the snapshot and its hash.
EXCLUDED_FIELDS = {
	"name",
	"owner",
	"creation",
	"modified",
	"modified_by",
	"docstatus",
	"idx",
	"doctype",
	"parent",
	"parentfield",
	"parenttype",
	"seed_snapshot",
	"publication_mode",
	"published_snapshot",
	"_user_tags",
	"_comments",
	"_assign",
	"_liked_by",
	"_seen",
}
GATED = "gated"


class AgentConfigSnapshot(Document):
	def validate(self):
		if not self.is_new() and self.has_value_changed("config_json"):
			frappe.throw(_("Snapshot configuration is immutable."))


def _clean(value):
	if isinstance(value, dict):
		return {k: _clean(v) for k, v in value.items() if k not in EXCLUDED_FIELDS}
	if isinstance(value, list):
		return [_clean(v) for v in value]
	return value


def capture_config(agent_doc) -> dict:
	"""Configuration of an Agent as a plain dict (child rows included, bookkeeping fields excluded)."""
	return _clean(json.loads(frappe.as_json(agent_doc.as_dict(no_default_fields=False))))


def hash_config(config: dict) -> str:
	blob = json.dumps(config, sort_keys=True, default=str, separators=(",", ":"))
	return hashlib.sha256(blob.encode()).hexdigest()


def _next_version(agent: str) -> int:
	rows = frappe.get_all(
		"Agent Config Snapshot",
		filters={"agent": agent},
		fields=["version"],
		order_by="version desc",
		limit=1,
	)
	return (cint(rows[0].version) if rows else 0) + 1


def create_draft(agent_doc) -> "AgentConfigSnapshot":
	"""Draft snapshot of the agent's current config; an existing draft with the same hash is reused."""
	config = capture_config(agent_doc)
	config_hash = hash_config(config)
	existing = frappe.db.get_value(
		"Agent Config Snapshot",
		{"agent": agent_doc.name, "config_hash": config_hash, "status": "draft"},
		"name",
	)
	if existing:
		return frappe.get_doc("Agent Config Snapshot", existing)
	snap = frappe.get_doc(
		{
			"doctype": "Agent Config Snapshot",
			"agent": agent_doc.name,
			"version": _next_version(agent_doc.name),
			"status": "draft",
			"config_json": json.dumps(config, sort_keys=True, default=str),
			"config_hash": config_hash,
			"created_by": frappe.session.user,
		}
	)
	snap.insert(ignore_permissions=True)
	return snap


def _load_gated_agent(agent: str):
	agent_doc = frappe.get_doc("Agent", agent)
	agent_doc.check_permission("write")
	if (agent_doc.get("publication_mode") or "off") != GATED:
		frappe.throw(_("Publication is off for agent {0}.").format(agent))
	return agent_doc


def _mark_published(agent_doc, snap, report=None, override_reason=None) -> None:
	previous = agent_doc.get("published_snapshot")
	if previous and previous != snap.name:
		frappe.db.set_value("Agent Config Snapshot", previous, "status", "superseded")
	values = {"status": "published", "published_on": now_datetime()}
	if report is not None:
		values["gate_report"] = json.dumps(report, sort_keys=True, default=str)
	if override_reason:
		values["override_reason"] = override_reason
	frappe.db.set_value("Agent Config Snapshot", snap.name, values)
	frappe.db.set_value("Agent", agent_doc.name, "published_snapshot", snap.name, update_modified=False)


def _record_override(agent_doc, snap, reason: str, report: dict) -> None:
	agent_doc.add_comment(
		"Comment",
		_("Evaluation gate overridden by {0} for snapshot {1} (v{2}). Reason: {3}").format(
			frappe.session.user, snap.name, snap.version, frappe.utils.escape_html(reason)
		),
	)


@frappe.whitelist(methods=["POST"])
def publish_agent(agent: str, override_reason: str | None = None) -> dict:
	"""Snapshot the agent's config and publish it if its Evaluation Gates pass.

	Returns ``{"status": "published"|"pending"|"unchanged", "snapshot", "report"}``; a failing blocking gate
	raises unless the caller holds ``evals.override`` and gives a reason (audited as a Comment).
	"""
	from huf.ai.evals import gates
	from huf.permissions import has_capability

	agent_doc = _load_gated_agent(agent)
	current = agent_doc.get("published_snapshot")
	snap_hash = hash_config(capture_config(agent_doc))
	if current and frappe.db.get_value("Agent Config Snapshot", current, "config_hash") == snap_hash:
		return {"status": "unchanged", "snapshot": current, "report": None}

	snap = create_draft(agent_doc)
	report = gates.check_gate(agent_doc.name, snap)
	if report["status"] == "pending":
		return {"status": "pending", "snapshot": snap.name, "report": report}

	reason = (override_reason or "").strip()
	if report["status"] == "fail":
		if not reason:
			frappe.throw(
				_("Evaluation gate failed; publish refused.") + "<br>" + gates.format_report(report),
				title=_("Publish refused"),
			)
		if not has_capability(frappe.session.user, "evals.override"):
			frappe.throw(
				_("Overriding a failed evaluation gate needs the evals.override capability."),
				frappe.PermissionError,
			)
		_record_override(agent_doc, snap, reason, report)
	else:
		reason = ""

	_mark_published(agent_doc, snap, report, reason or None)
	return {"status": "published", "snapshot": snap.name, "report": report}


@frappe.whitelist(methods=["POST"])
def rollback_agent(agent: str, snapshot: str) -> dict:
	"""Restore a previously published snapshot's configuration onto the Agent and publish it again."""
	agent_doc = _load_gated_agent(agent)
	snap = frappe.get_doc("Agent Config Snapshot", snapshot)
	if snap.agent != agent_doc.name:
		frappe.throw(_("Snapshot {0} does not belong to agent {1}.").format(snapshot, agent))
	if snap.status not in ("published", "superseded"):
		frappe.throw(_("Only a snapshot that was published can be rolled back to."))
	agent_doc.update(json.loads(snap.config_json or "{}"))
	agent_doc.save()
	_mark_published(agent_doc, snap)
	agent_doc.add_comment("Comment", _("Rolled back to snapshot {0} (v{1}).").format(snap.name, snap.version))
	return {"status": "published", "snapshot": snap.name}
