# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppTemplate`` config kind: one template at Meta, reviewed by Meta.

``metadata.name`` is the template name at Meta (lowercase letters, digits, underscore) and ``spec.language`` its language code;
``spec.body``, ``header``, ``footer``, ``buttons``, ``sample_values`` ... are the keys ``create_template`` takes. ``spec.category``
and ``spec.gateway`` (the number whose business account owns the template) are required; ``spec.solutions`` declares which
solutions use it. One manifest is one template in one language: frappe_whatsapp keeps ``WhatsApp Templates.template_name``
unique, so a second language under the same name cannot be mirrored locally (the apply would resubmit it every time). Name
one template per language (``pickup_reminder``, ``pickup_reminder_ar``).

Plan is the validator: the definition goes through Meta's published limits (``whatsapp_templates.validate_template_spec``)
and the findings come back as ``issues`` with a pointer such as ``/spec/body``. Plan makes no Graph call. Apply is the external
step: it runs after every local write, creates the template or edits a changed one, and reports ``submitted`` with an
``operation_id``; Meta's review result arrives as ``operation.completed`` or ``operation.failed`` events (``huf.ai.events``).
An approved template is only edited within Meta's edit allowance; the refusal is reported as is.

Pruning unlinks a template (it stays at Meta); ``prune_external`` deletes it. The gate is the ``whatsapp.templates.manage``
capability (create and edit) or the DocType permission; deleting needs ``system.integrations.manage``.
"""

from __future__ import annotations

import json

import frappe

from huf.api.v1.config import gates, ledger
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.errors import RefusedError
from huf.api.v1.errors import ValidationError
from huf.ai.whatsapp.setup import template_direct_kind as direct

DOCTYPE = "WhatsApp Templates"
_CAPS = {"read": "whatsapp.templates.manage", "create": "whatsapp.templates.manage", "write": "whatsapp.templates.manage", "delete": "system.integrations.manage"}
_BODY_KEYS = {
	"body", "template", "header", "header_type", "sample", "header_handle", "footer", "buttons", "sample_values", "named_samples",
	"header_named_samples", "parameter_format", "ttl_seconds", "cards", "limited_time_offer",
}


def _bridge():
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	return bridge


def _field_pointer(field: str | None) -> str:
	return "/spec/" + field.replace(".", "/").replace("[", "/").replace("]", "") if field else "/spec"


class WhatsAppTemplateApplier(Applier):
	kind = "WhatsAppTemplate"
	doctype = DOCTYPE
	external = True

	# --- permissions --------------------------------------------------------

	def check_permission(self, action, manifest=None, doc=None):
		return gates.allowed(DOCTYPE, action, _CAPS, doc)

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return {"gateway", "category", "language", "solutions"} | _BODY_KEYS | direct.LIBRARY_KEYS

	def extra_schema_properties(self):
		return {
			"gateway": {"type": "string", "description": "The WhatsAppGateway whose business account owns the template."},
			"category": {"type": "string", "enum": ["UTILITY", "MARKETING", "AUTHENTICATION"]},
			"language": {"type": "string", "description": "Meta language code, such as en or ar. One language per template name."},
			"solutions": {"type": "array", "items": {"type": "string"}, "description": "Solution manifest names that use this template."},
			"body": {"type": "string"}, "header": {"type": ["string", "object"]}, "header_type": {"type": "string"},
			"sample": {"type": "string"}, "header_handle": {"type": "string"}, "footer": {"type": "string"},
			"buttons": {"type": "array", "items": {"type": "object"}}, "sample_values": {"type": ["string", "array"]},
			"named_samples": {"type": ["object", "array"]}, "header_named_samples": {"type": ["object", "array"]},
			"parameter_format": {"type": "string", "enum": ["POSITIONAL", "NAMED"]}, "ttl_seconds": {"type": "integer"},
			"template": {"type": "string", "description": "Alias of body."}, "cards": {"type": "array", "items": {"type": "object"}},
			"limited_time_offer": {"type": "object"},
			"library_template_name": {"type": "string", "description": "Create from Meta's template library (direct mode, UTILITY only)."},
			"library_template_body_inputs": {"type": "object"}, "library_template_button_inputs": {"type": "array", "items": {"type": "object"}},
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		if not isinstance(spec.get("gateway"), str) or not spec["gateway"].strip():
			raise ValidationError(f"{label}: spec.gateway is required.")
		if spec.get("category") not in ("UTILITY", "MARKETING", "AUTHENTICATION"):
			raise ValidationError(f"{label}: spec.category must be UTILITY, MARKETING or AUTHENTICATION.")
		if not isinstance(spec.get("language"), str) or not spec["language"].strip():
			raise ValidationError(f"{label}: spec.language is required (one language per template name).")
		solutions = spec.get("solutions", [])
		if not isinstance(solutions, list) or not all(isinstance(s, str) and s for s in solutions):
			raise ValidationError(f"{label}: spec.solutions must be a list of solution names.")

	def references(self, manifest):
		return [("WhatsAppGateway", "Gateway", manifest.spec["gateway"])]

	# --- helpers ----------------------------------------------------------------

	def _payload(self, manifest) -> dict:
		spec = manifest.spec
		return {"template_name": manifest.name, "category": spec["category"], "language_code": spec["language"], **{k: spec[k] for k in _BODY_KEYS if k in spec}}

	def _docname(self, manifest) -> str:
		return f"{manifest.name}-{manifest.spec['language']}"

	def _account(self, manifest) -> str | None:
		if direct.is_direct(manifest.spec["gateway"]):
			return direct.usage_key(manifest.spec["gateway"])  # Template Usage key of a gateway with no WhatsApp Account
		return frappe.db.get_value("Gateway", manifest.spec["gateway"], "whatsapp_account") or None

	# --- plan: the validator --------------------------------------------------------

	def issues(self, manifest, siblings=frozenset()):
		if direct.is_direct(manifest.spec["gateway"], siblings):
			return direct.issues(manifest, _BODY_KEYS, _field_pointer)
		bridge = _bridge()
		if manifest.spec.get("library_template_name"):
			return [{"path": "/spec/library_template_name", "code": "template.library_needs_direct", "severity": "error",
				"message": f"{manifest.label}: a template from Meta's library is created for a gateway without a WhatsApp Account."}]
		if not bridge.is_available():
			return [{"path": "/spec", "code": "template.bridge_unavailable", "severity": "error",
				"message": f"{manifest.label}: creating templates needs the frappe_whatsapp app on this site."}]
		found = []
		gateway = manifest.spec["gateway"]
		if ("WhatsAppGateway", gateway) not in siblings and frappe.db.exists("Gateway", gateway) and not self._account(manifest):
			found.append({"path": "/spec/gateway", "code": "template.no_account", "severity": "error",
				"message": f"{manifest.label}: gateway '{gateway}' has no WhatsApp Account, so a template cannot be created for it."})
		error = bridge.validate_create_payload(self._payload(manifest)).get("error")
		if error:
			problems = error.get("errors") or [{"field": None, "code": error.get("error"), "message": error.get("message") or error.get("error")}]
			for problem in problems:
				found.append({"path": _field_pointer(problem.get("field")), "code": f"template.{problem.get('code') or 'invalid'}",
					"message": f"{manifest.label}: {problem.get('message')}", "severity": "error"})
		return found

	# --- identity and diff ---------------------------------------------------------

	def locate(self, name):
		return frappe.db.get_value(DOCTYPE, {"actual_name": name}, "name") if frappe.db.exists("DocType", DOCTYPE) else None

	def locate_manifest(self, manifest):
		return direct.locate(manifest) if direct.is_direct(manifest.spec["gateway"]) else self.locate(manifest.name)

	def doctype_for(self, docname):
		return direct.store.DOCTYPE if frappe.db.exists(direct.store.DOCTYPE, docname) else DOCTYPE

	def docname_of(self, outcome, manifest):
		return outcome.get("docname") if isinstance(outcome, dict) and outcome.get("docname") else self.locate(manifest.name) or manifest.name

	def _live_spec(self, docname: str) -> dict:
		bridge = _bridge()
		row = frappe.db.get_value(DOCTYPE, docname, bridge._ROW_FIELDS, as_dict=True)
		spec, _ = bridge.wt.validate_template_spec(bridge._current_payload(row, bridge._get_extra(row.get("whatsapp_account"), docname)))
		return spec

	def _want_spec(self, manifest) -> dict:
		spec, _ = _bridge().wt.validate_template_spec(self._payload(manifest))
		return spec

	_COMPARED = ("body", "header_type", "header_text", "footer", "sample_values", "buttons", "category", "ttl_seconds", "parameter_format")

	def _changed_fields(self, live: dict, want: dict) -> list[str]:
		return [k for k in self._COMPARED if json.dumps(live.get(k), sort_keys=True, default=str) != json.dumps(want.get(k), sort_keys=True, default=str)]

	def create_changes(self, manifest):
		return [{"field": "template", "from": None, "to": f"submit {self._docname(manifest)} to Meta for review"}]

	def diff(self, live, manifest):
		if live.doctype == direct.store.DOCTYPE:
			fields = direct.changed_fields(live, manifest, _BODY_KEYS)
			changes = [{"field": "template", "from": "live", "to": "edit and resubmit", "fields": fields}] if fields else []
			return changes + [{"field": "solutions", "from": None, "to": s} for s in manifest.spec.get("solutions", []) if not self._declared(manifest, s)]
		if (live.get("language_code") or "") != manifest.spec["language"]:
			raise ValidationError(f"{manifest.label}: the language of an existing template cannot change; use a new template name.")
		changes = []
		fields = self._changed_fields(self._live_spec(live.name), self._want_spec(manifest))
		if fields:
			changes.append({"field": "template", "from": "live", "to": "edit and resubmit", "fields": fields})
		for solution in manifest.spec.get("solutions", []):
			if not self._declared(manifest, solution):
				changes.append({"field": "solutions", "from": None, "to": solution})
		return changes

	def _declared(self, manifest, solution: str) -> bool:
		sol, account = ledger.docname_of("Solution", solution), self._account(manifest)
		if not sol or not account:
			return False
		return bool(frappe.db.exists("Template Usage", {"whatsapp_account": account, "template": manifest.name, "language": manifest.spec["language"], "solution": sol}))

	# --- apply: the external step ---------------------------------------------------

	def _operation_id(self, manifest) -> str:
		"""One id per submission: a template submitted again after it was deleted is a new operation, not a repeat."""
		return f"op_{frappe.generate_hash(length=16)}"

	def _fail(self, manifest, result) -> None:
		if isinstance(result, dict) and result.get("success") and result.get("mirrored") is False:
			raise RefusedError(f"{manifest.label}: Meta accepted the template but it could not be recorded locally: {result.get('mirror_error')}", code="template_mirror_failed")
		if isinstance(result, dict) and result.get("success") is False or (isinstance(result, dict) and result.get("error")):
			errors = result.get("errors") or []
			detail = "; ".join(e.get("message", "") for e in errors) or result.get("message") or result.get("error")
			raise RefusedError(f"{manifest.label}: {detail}", code=f"template_{result.get('error') or 'refused'}")

	def _sync(self, manifest):
		from huf.ai.solutions import template_usage

		bridge = _bridge()
		account = self._account(manifest)
		if not account:
			raise RefusedError(f"{manifest.label}: gateway '{manifest.spec['gateway']}' has no WhatsApp Account.", code="template_no_account")
		op, docname, payload = self._operation_id(manifest), self._docname(manifest), self._payload(manifest)
		if direct.is_direct(manifest.spec["gateway"]):
			docname = direct.sync(manifest, _BODY_KEYS, bool(direct.locate(manifest)), self._fail)
		elif not frappe.db.exists(DOCTYPE, docname):
			self._fail(manifest, bridge.create_template(account, payload))
		elif self._changed_fields(self._live_spec(docname), self._want_spec(manifest)):
			edit = {k: v for k, v in payload.items() if k not in ("template_name", "language_code")}
			self._fail(manifest, bridge.edit_template(docname, edit))
		for solution in manifest.spec.get("solutions", []):
			sol = ledger.docname_of("Solution", solution)
			if not sol:
				raise RefusedError(f"{manifest.label}: solution '{solution}' has not been applied.", code="solution_not_found")
			template_usage.declare(account, manifest.name, manifest.spec["language"], sol)
		return {"operation_id": op, "docname": docname}

	def create(self, manifest):
		return self._sync(manifest)

	def update(self, doc, manifest):
		return self._sync(manifest)

	def delete(self, docname):
		if frappe.db.exists(direct.store.DOCTYPE, docname):
			result = direct.delete(docname)
			if isinstance(result, dict) and result.get("error"):
				raise RefusedError(f"WhatsAppTemplate/{docname}: {result.get('message') or result.get('error')}", code=f"template_{result['error']}")
			return
		name = frappe.db.get_value(DOCTYPE, docname, "actual_name") or docname
		for row in frappe.get_all(DOCTYPE, filters={"actual_name": name}, pluck="name"):
			result = _bridge().delete_template(row)
			if isinstance(result, dict) and result.get("error"):
				raise RefusedError(f"WhatsAppTemplate/{name}: {result.get('message') or result.get('error')}", code=f"template_{result['error']}")


APPLIERS = (WhatsAppTemplateApplier,)
