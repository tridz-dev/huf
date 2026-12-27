# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppForm`` config kind: a WhatsApp Flow (a form) on a gateway's business account.

``metadata.name`` is the flow name at Meta (``^[a-z][a-z0-9_]*$``), ``spec.definition`` the Flow JSON, ``spec.categories`` Meta's
categories, ``spec.publish`` whether to publish it. Apply creates a draft flow, uploads the JSON, reads Meta's validation errors
and publishes only when there are none: a form with validation errors stays a draft and the item fails with the errors, so a
broken form never goes live. It works in direct mode (gateway credentials only), with no frappe_whatsapp bridge.

A published form is immutable at Meta. Changing the definition of a published form is therefore a plan error
(``form.published_immutable``) unless ``spec.version`` is raised: the form is then a new flow named ``<name>_v<version>`` and the
plan shows a ``replace`` (the old flow stays published until you prune or deprecate it). Prune unlinks a form; ``prune_external``
deletes a draft or deprecates a published one.

Plan makes no Graph call: it checks the name, categories and the shape of the JSON (a version, screens with unique ids and
layouts, routing targets that exist). Meta's own validation runs at apply.
"""

from __future__ import annotations

import hashlib
import json
import re

import frappe

from huf.ai.flowjson.rules import layout_problems
from huf.api.v1.config import differ, gates, ledger
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.errors import RefusedError
from huf.api.v1.errors import ValidationError

DOCTYPE = "WhatsApp Flow Cache"
_CAPS = {"*": ("whatsapp.flows.manage", "system.integrations.manage")}
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,199}$")
_SCREEN_ID = re.compile(r"^[A-Za-z_]+$")


def _flows():
	from huf.ai.channels import wa_flows

	return wa_flows


def structure_issues(definition) -> list[tuple[str, str, str]]:
	"""`(pointer, code, message)` for the shape problems Meta would reject anyway; pure."""
	found = []
	if not isinstance(definition.get("version"), str):
		found.append(("/spec/definition/version", "form.version", "The Flow JSON needs a version string such as \"7.0\"."))
	screens = definition.get("screens")
	if not isinstance(screens, list) or not screens:
		return found + [("/spec/definition/screens", "form.screens", "The Flow JSON needs at least one screen.")]
	seen = set()
	for i, screen in enumerate(screens):
		sid = screen.get("id") if isinstance(screen, dict) else None
		if not isinstance(sid, str) or not _SCREEN_ID.match(sid):
			found.append((f"/spec/definition/screens/{i}/id", "form.screen_id", "A screen id is letters and underscores only."))
		elif sid in seen:
			found.append((f"/spec/definition/screens/{i}/id", "form.screen_id_duplicate", f"Screen id {sid} is used twice."))
		else:
			seen.add(sid)
		if not isinstance(screen, dict) or not isinstance(screen.get("layout"), dict):
			found.append((f"/spec/definition/screens/{i}/layout", "form.layout", "A screen needs a layout."))
		else:
			found += [(f"/spec/definition/screens/{i}/{path}", code, message) for path, code, message in layout_problems(screen)]
	routing = definition.get("routing_model")
	for source, targets in (routing.items() if isinstance(routing, dict) else []):
		for target in targets or []:
			if target not in seen:
				found.append((f"/spec/definition/routing_model/{source}", "form.routing_target", f"{source} routes to {target}, which is not a screen."))
	return found


class WhatsAppFormApplier(Applier):
	kind = "WhatsAppForm"
	doctype = DOCTYPE
	external = True

	# --- identity and permission --------------------------------------------

	def locate(self, name):
		docname = ledger.docname_of(self.kind, name)
		return docname if docname and frappe.db.exists(DOCTYPE, docname) else None

	def check_permission(self, action, manifest=None, doc=None):
		return gates.allowed(DOCTYPE, action, _CAPS, doc)

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return {"gateway", "categories", "definition", "publish", "version"}

	def extra_schema_properties(self):
		return {
			"gateway": {"type": "string", "description": "The WhatsAppGateway whose business account owns the form."},
			"categories": {"type": "array", "items": {"type": "string"}, "description": "Meta categories, such as APPOINTMENT_BOOKING or OTHER."},
			"definition": {"type": "object", "description": "The Flow JSON (version, screens, routing_model)."},
			"publish": {"type": "boolean", "description": "Publish after Meta reports no validation errors. A published form cannot change."},
			"version": {"type": "integer", "minimum": 1, "description": "Raise it to replace a published form with a new flow named <name>_v<version>."},
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		if not isinstance(spec.get("gateway"), str) or not spec["gateway"].strip():
			raise ValidationError(f"{label}: spec.gateway is required.")
		if not isinstance(spec.get("definition"), dict):
			raise ValidationError(f"{label}: spec.definition is required and must be the Flow JSON object.")
		cats = spec.get("categories", ["OTHER"])
		wa = _flows()
		if not isinstance(cats, list) or not cats or any(c not in wa.FLOW_CATEGORIES for c in cats):
			raise ValidationError(f"{label}: spec.categories must be a list from: {', '.join(wa.FLOW_CATEGORIES)}.")
		if "publish" in spec and not isinstance(spec["publish"], bool):
			raise ValidationError(f"{label}: spec.publish must be a boolean.")
		version = spec.get("version")
		if version is not None and (isinstance(version, bool) or not isinstance(version, int) or version < 1):
			raise ValidationError(f"{label}: spec.version must be an integer of 1 or more.")

	def references(self, manifest):
		return [("WhatsAppGateway", "Gateway", manifest.spec["gateway"])]

	# --- helpers ----------------------------------------------------------------

	def _meta_name(self, manifest) -> str:
		version = manifest.spec.get("version")
		return f"{manifest.name}_v{version}" if version and version > 1 else manifest.name

	def _categories(self, manifest) -> list[str]:
		return list(manifest.spec.get("categories") or ["OTHER"])

	def _definition_hash(self, manifest) -> str:
		return hashlib.sha256(json.dumps([manifest.spec["definition"], self._categories(manifest)], sort_keys=True, default=str).encode()).hexdigest()[:32]

	def secret_fingerprint(self, manifest):
		"""The ledger keeps the hash of the definition last uploaded (it is not a secret) so a changed form is found without a Graph call."""
		return self._definition_hash(manifest)

	def _changed(self, manifest) -> bool:
		return ledger.stored_secret(manifest.kind, manifest.name) != self._definition_hash(manifest)

	# --- plan: the validator ----------------------------------------------------------

	def issues(self, manifest, siblings=frozenset()):
		label, found = manifest.label, []
		if not _NAME.match(self._meta_name(manifest)):
			found.append({"path": "/spec", "code": "form.name", "severity": "error",
				"message": f"{label}: the flow name must be lowercase letters, digits and underscores, starting with a letter."})
		for pointer, code, message in structure_issues(manifest.spec["definition"]):
			found.append({"path": pointer, "code": code, "message": f"{label}: {message}", "severity": "error"})
		gateway = manifest.spec["gateway"]
		if ("WhatsAppGateway", gateway) not in siblings and frappe.db.exists("Gateway", gateway):
			try:
				if not _flows().token_check.resolve_credentials(gateway).get("waba_id"):
					raise ValueError
			except Exception:
				found.append({"path": "/spec/gateway", "code": "form.no_waba", "severity": "error",
					"message": f"{label}: gateway '{gateway}' has no WhatsApp Business Account ID or access token."})
		docname = self.locate(manifest.name)
		if docname:
			live = frappe.db.get_value(DOCTYPE, docname, ["flow_name", "status"], as_dict=True)
			if live.flow_name == self._meta_name(manifest) and str(live.status).upper() == "PUBLISHED" and self._changed(manifest):
				found.append({"path": "/spec/definition", "code": "form.published_immutable", "severity": "error",
					"message": f"{label}: '{live.flow_name}' is published and Meta does not allow changes. Raise spec.version to publish a new form."})
		return found

	# --- diff ---------------------------------------------------------------------------

	def create_changes(self, manifest):
		verb = "create and publish" if manifest.spec.get("publish") else "create a draft"
		return [{"field": "form", "from": None, "to": f"{verb} {self._meta_name(manifest)} on Meta"}]

	def diff(self, live, manifest):
		meta = self._meta_name(manifest)
		status = str(live.status or "").upper()
		if live.flow_name != meta:
			return [{"field": "form", "from": live.flow_name, "to": meta, "replace": True}]
		changes = []
		if status != "PUBLISHED" and self._changed(manifest):
			changes.append({"field": "definition", "from": "uploaded", "to": "upload the changed Flow JSON"})
		if manifest.spec.get("publish") and status == "DRAFT":
			changes.append({"field": "status", "from": "DRAFT", "to": "PUBLISHED"})
		return changes

	# --- apply: the external step ---------------------------------------------------------

	def _gateway(self, manifest) -> str:
		return manifest.spec["gateway"]

	def _upload_and_publish(self, manifest, flow_id: str):
		wa = _flows()
		gateway = self._gateway(manifest)
		uploaded = wa.upload_flow_json_api(gateway, flow_id, manifest.spec["definition"])
		errors = uploaded["validation_errors"] or wa.fetch_flow_validation(gateway, flow_id)
		if errors:
			raise RefusedError(
				f"{manifest.label}: Meta reports {len(errors)} validation error(s); the form stays a draft: "
				+ "; ".join(str(e.get("message") or e.get("error")) for e in errors[:3]),
				code="form_validation_failed", details={"validation_errors": errors},
			)
		if manifest.spec.get("publish"):
			wa.publish_flow_api(gateway, flow_id)

	def _row(self, manifest, flow_id: str):
		wa = _flows()
		wa.sync_flows(self._gateway(manifest), 1)
		return frappe.get_doc(DOCTYPE, frappe.db.get_value(DOCTYPE, {"gateway": self._gateway(manifest), "flow_id": flow_id}))

	def create(self, manifest):
		wa = _flows()
		meta = self._meta_name(manifest)
		# a draft left by an earlier apply that Meta refused is adopted, not duplicated
		same = [r for r in wa.sync_flows(self._gateway(manifest), 1) if r["flow_name"] == meta]
		if any(str(r["status"]).upper() != "DRAFT" for r in same):
			raise RefusedError(f"{manifest.label}: a published flow named '{meta}' already exists; raise spec.version to publish a new one.", code="form_name_taken")
		flow_id = same[0]["flow_id"] if same else wa.create_flow_api(self._gateway(manifest), meta, self._categories(manifest))["id"]
		if not flow_id:
			raise RefusedError(f"{manifest.label}: Meta did not return a flow id.", code="form_create_failed")
		try:
			self._upload_and_publish(manifest, flow_id)
		finally:
			self._row(manifest, flow_id)  # the draft is recorded even when validation refused it
		return self._row(manifest, flow_id)

	def update(self, doc, manifest):
		if doc.flow_name != self._meta_name(manifest):
			return self.create(manifest)  # a new version: a new flow
		if str(doc.status).upper() == "DRAFT":
			self._upload_and_publish(manifest, doc.flow_id)
		return self._row(manifest, doc.flow_id)

	def delete(self, docname):
		import requests

		wa = _flows()
		row = frappe.db.get_value(DOCTYPE, docname, ["gateway", "flow_id", "status"], as_dict=True)
		creds = wa.token_check.resolve_credentials(row.gateway)
		if str(row.status).upper() == "PUBLISHED":
			wa._post(row.gateway, f"{row.flow_id}/deprecate")
		elif str(row.status).upper() == "DRAFT":
			requests.delete(f"{creds['base']}/{row.flow_id}", headers={"Authorization": f"Bearer {creds['token']}"}, timeout=wa.token_check.HTTP_TIMEOUT, allow_redirects=False)
		frappe.delete_doc(DOCTYPE, docname, ignore_permissions=True)


APPLIERS = (WhatsAppFormApplier,)
