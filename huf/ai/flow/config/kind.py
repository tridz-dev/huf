# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``Flow`` config kind: a flow definition (and optionally its published state) as code.

``spec.definition`` is the flow graph (the same object ``definition_json`` stores). Plan compares the canonical graph, so
re-applying an unchanged flow is a no-op and a one-node change is one ``update`` whose entry names the added, removed and
changed nodes. ``spec.publish: true`` makes the flow Active and records one Flow Version (an unchanged graph is not
recorded twice, as with ``publish_flow``); ``false`` takes it back to Draft; leaving it out leaves the status alone.
``spec.live_send`` is switched on after the publish, because every republish turns it off (see ``Flow Definition``).

Plan is the flow validator: structural errors, unfinished steps (an error when publishing, a warning for a draft) and the
activation rules come back as ``issues`` with a JSON pointer into the manifest, before anything is written.
Webhook secrets are never part of a manifest; an update keeps the ones the live flow holds.

The write is gated by the DocType permission or by the ``flows.create`` / ``flows.manage`` capabilities, so a service role
without DocPerms can apply flows.
"""

from __future__ import annotations

import json

import frappe

from huf.api.v1.config import differ, gates
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.schemas import FieldSpec
from huf.api.v1.errors import ValidationError

STR, BOOL = FieldSpec("str"), FieldSpec("bool")
DOCTYPE = "Flow Definition"
CAPABILITIES = {"read": ("flows.use", "flows.manage"), "create": "flows.create", "write": "flows.manage", "delete": "flows.manage"}


def canonical(graph) -> str:
	"""Order-independent text of a graph without webhook secrets or pinned samples."""
	from huf.ai.flow.support.redact import drop_webhook_secrets

	return json.dumps(drop_webhook_secrets(graph) if isinstance(graph, dict) else graph, sort_keys=True, separators=(",", ":"), default=str)


def _graph(raw) -> dict:
	if isinstance(raw, dict):
		return raw
	try:
		out = json.loads(raw or "{}")
	except (TypeError, ValueError):
		return {}
	return out if isinstance(out, dict) else {}


def _node_pointer(graph: dict, node_id) -> str:
	nodes = graph.get("nodes")
	if isinstance(nodes, list):
		for index, node in enumerate(nodes):
			if isinstance(node, dict) and node.get("id") == node_id:
				return f"/definition/nodes/{index}"
	elif isinstance(nodes, dict) and node_id in nodes:
		return f"/definition/nodes/{node_id}"
	return "/definition"


class FlowApplier(Applier):
	kind = "Flow"
	doctype = DOCTYPE
	name_field = "flow_id"
	scalars = {"flow_name": STR, "description": STR, "category": STR}
	create_defaults = {"status": "Draft"}
	skip_unchanged = True  # graph, status and live_send all live on the Flow record

	# --- permissions --------------------------------------------------------

	def check_permission(self, action, manifest=None, doc=None):
		return gates.allowed(DOCTYPE, action, CAPABILITIES, doc)

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return super().allowed_keys() | {"definition", "publish", "note", "live_send"}

	def extra_schema_properties(self):
		return {
			"definition": {"type": "object", "description": "The flow graph (schema_version, metadata, entry, nodes). Webhook secrets are not part of it."},
			"publish": {"type": "boolean", "description": "true: Active and one Flow Version per changed graph. false: Draft. Absent: status untouched."},
			"note": {"type": "string", "description": "Note kept on the Flow Version a publish creates."},
			"live_send": {"type": "boolean", "description": "Let the flow send real messages. Applied after the publish."},
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		if not isinstance(spec.get("definition"), dict):
			raise ValidationError(f"{label}: spec.definition is required and must be an object.")
		for key, kind in (("publish", bool), ("live_send", bool), ("note", str)):
			if key in spec and not isinstance(spec[key], kind):
				raise ValidationError(f"{label}: spec.{key} must be {'a boolean' if kind is bool else 'a string'}.")
		if spec.get("live_send") and spec.get("publish") is False:
			raise ValidationError(f"{label}: spec.live_send needs the flow to be published.")

	def issues(self, manifest, siblings=frozenset()):
		"""The flow validator, as plan findings. Publishing needs a finished flow; a draft only a sound one."""
		from huf.ai.graph.error_copy import describe_error
		from huf.ai.graph.validation.flow_validation import AppValidationError, validate_flow
		from huf.ai.graph.validator import MODE_DRAFT, MODE_PUBLISH
		from huf.huf.doctype.flow_definition.activation_rules import collect_activation_problems

		defn = manifest.spec["definition"]
		publishing = manifest.spec.get("publish") is True
		result = validate_flow(defn, MODE_PUBLISH if publishing else MODE_DRAFT, flow_id=manifest.name)
		found = []
		for err in result.errors:
			text = err.message if isinstance(err, AppValidationError) else describe_error(defn, err)
			found.append({"path": _node_pointer(defn, getattr(err, "node_id", None)), "code": "flow.invalid", "message": text, "severity": "error"})
		for issue in result.issues:
			found.append({
				"path": _node_pointer(defn, issue.node_id), "code": f"flow.unfinished.{issue.code}" if issue.code else "flow.unfinished",
				"message": issue.message, "severity": "error" if publishing else "warning",
			})
		if publishing and not result.errors:
			for problem in collect_activation_problems(defn):
				found.append({"path": "/definition", "code": "flow.activation", "message": str(problem), "severity": "error"})
		return found

	# --- desired state and diff ---------------------------------------------

	def _wanted_status(self, manifest) -> str | None:
		publish = manifest.spec.get("publish")
		return None if publish is None else ("Active" if publish else "Draft")

	def create_changes(self, manifest):
		changes = super().create_changes(manifest)
		nodes = _graph(manifest.spec["definition"]).get("nodes") or []
		changes.append({"field": "definition", "from": None, "to": f"{len(nodes)} steps"})
		if status := self._wanted_status(manifest):
			changes.append({"field": "status", "from": None, "to": status})
		if manifest.spec.get("live_send"):
			changes.append({"field": "live_send", "from": None, "to": True})
		return changes

	def _definition_changed(self, live, manifest) -> bool:
		return canonical(_graph(live.get("definition_json"))) != canonical(manifest.spec["definition"])

	def diff(self, live, manifest):
		from huf.ai.flow.versions.diff import diff_graphs

		changes = super().diff(live, manifest)
		before = _graph(live.get("definition_json"))
		after = manifest.spec["definition"]
		changed = self._definition_changed(live, manifest)
		if changed:
			from huf.ai.flow.support.redact import drop_webhook_secrets

			raw = diff_graphs(drop_webhook_secrets(before), drop_webhook_secrets(after))
			steps = {
				"added": [n.get("id") for n in raw["added"]], "removed": [n.get("id") for n in raw["removed"]],
				"changed": [{"id": n["id"], "fields": n["fields"]} for n in raw["changed"]], "meta": raw.get("meta_changed", []),
			}
			changes.append({"field": "definition", "from": f"{len(before.get('nodes') or [])} steps", "to": f"{len(after.get('nodes') or [])} steps", "steps": steps})
		status = self._wanted_status(manifest)
		becomes_active = status == "Active" and (live.get("status") != "Active" or changed)
		if status and status != live.get("status"):
			changes.append({"field": "status", "from": live.get("status"), "to": status})
		if manifest.spec.get("live_send") and (not live.get("live_send") or changed or status == "Active" and live.get("status") != "Active"):
			changes.append({"field": "live_send", "from": bool(live.get("live_send")), "to": True})
		elif manifest.spec.get("live_send") is False and live.get("live_send"):
			changes.append({"field": "live_send", "from": True, "to": False})
		if becomes_active and not any(c["field"] == "status" for c in changes):
			changes.append({"field": "version", "from": None, "to": "publish a new Flow Version"})
		return changes

	# --- writes ---------------------------------------------------------------

	def _guard(self, name, action="edit"):
		from huf.ai.flow.app_scope.api_guards import guard_flow, guard_huf_flow

		guard_flow(name, action)
		if action == "publish":
			guard_huf_flow(name)

	def _fields(self, manifest, create: bool = False) -> dict:
		values = dict(self.desired_scalars(manifest))
		if create:
			values.setdefault("flow_name", (manifest.spec["definition"].get("metadata") or {}).get("name") or manifest.name)
		return values

	def _publish(self, doc, manifest) -> None:
		from huf.ai.flow.versions.service import record_publication

		self._guard(doc.name, "publish")
		if doc.status != "Active":
			doc.status = "Active"
			doc.flags.ignore_permissions = True
			doc.save()
			from huf.ai.flow.triggers import clear_trigger_cache

			clear_trigger_cache()
		record_publication(doc.name, manifest.spec.get("note"))

	def _after(self, doc, manifest) -> None:
		status = self._wanted_status(manifest)
		if status == "Active":
			self._publish(doc, manifest)
		elif status == "Draft" and doc.status != "Draft":
			doc.status = "Draft"
			doc.flags.ignore_permissions = True
			doc.save()
		want = manifest.spec.get("live_send")
		if want is not None and bool(doc.live_send) != bool(want):
			doc.reload()
			doc.live_send = 1 if want else 0
			doc.flags.ignore_permissions = True
			doc.save()

	def create(self, manifest):
		self._guard(manifest.name)
		doc = frappe.get_doc({
			"doctype": DOCTYPE, "flow_id": manifest.name, **self.create_defaults, **self._fields(manifest, create=True),
			"definition_json": json.dumps(manifest.spec["definition"]),
		})
		doc.insert(ignore_permissions=True)
		self._after(doc, manifest)
		return doc

	def update(self, doc, manifest):
		from huf.ai.flow.versions.service import restore_secrets

		self._guard(doc.name)
		fields = self._fields(manifest, create=True)
		dirty = bool(differ.diff_scalars(doc, fields)) or self._definition_changed(doc, manifest)
		for fieldname, value in fields.items():
			doc.set(fieldname, value)
		if self._definition_changed(doc, manifest):
			keep = restore_secrets(manifest.spec["definition"], _graph(doc.definition_json))
			doc.definition_json = json.dumps(keep)
		doc.flags.ignore_permissions = True
		if dirty:
			doc.save()
		self._after(doc, manifest)
		return doc

	def delete(self, docname):
		self._guard(docname)
		frappe.delete_doc(DOCTYPE, docname, ignore_permissions=True)


APPLIERS = (FlowApplier,)
