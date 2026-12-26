# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``RoutingRules`` config kind: the ordered routing rules of one gateway.

``metadata.name`` is the gateway; ``spec.rules`` replaces the whole rule table (rows are keyword, first-message,
contact-attribute and fallback rules, exactly the ``Gateway Routing Rule`` fields). A rule that routes to a solution names it by
its manifest name (the ``Solution`` kind's ``metadata.name``); the applier writes the solution's document name. The write
is ``rules_api.save_rules``, so its checks run unchanged; plan runs the same checks as ``issues``. A rule that points at a
solution created in the same request is checked once that solution exists, at apply time.

Pruning the kind clears the rules and leaves the gateway. Gate: write permission on the Gateway or the ``system.integrations.manage`` capability.
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import differ, gates, ledger
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.errors import ValidationError

_FIELDS = ("rule_type", "match_value", "attribute", "target_type", "target", "priority", "enabled")
_TYPES = ("keyword", "first_message", "contact_attribute", "fallback")
_TARGETS = ("solution", "agent", "human")


def _as_row(row: dict) -> dict:
	return {"rule_type": row["rule_type"], "match_value": row.get("match_value", ""), "attribute": row.get("attribute", ""),
		"target_type": row["target_type"], "target": row.get("target", ""), "priority": row.get("priority", 0), "enabled": row.get("enabled", True)}


class RoutingRulesApplier(Applier):
	kind = "RoutingRules"
	doctype = "Gateway"

	def check_permission(self, action, manifest=None, doc=None):
		return gates.allowed("Gateway", "write", {"*": "system.integrations.manage"})

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return {"rules"}

	def extra_schema_properties(self):
		return {
			"rules": {
				"type": "array", "description": "The complete rule table of the gateway named by metadata.name.",
				"items": {
					"type": "object", "required": ["rule_type", "target_type"], "additionalProperties": False,
					"properties": {
						"rule_type": {"type": "string", "enum": list(_TYPES)}, "match_value": {"type": "string"},
						"attribute": {"type": "string"}, "target_type": {"type": "string", "enum": list(_TARGETS)},
						"target": {"type": "string", "description": "A Solution manifest name, an agent name, or empty for human."},
						"priority": {"type": "integer"}, "enabled": {"type": "boolean"},
					},
				},
			}
		}

	def validate(self, manifest):
		super().validate(manifest)
		rules, label = manifest.spec.get("rules"), manifest.label
		if not isinstance(rules, list):
			raise ValidationError(f"{label}: spec.rules is required and must be a list.")
		for i, row in enumerate(rules):
			where = f"{label}: spec.rules[{i}]"
			if not isinstance(row, dict):
				raise ValidationError(f"{where} must be an object.")
			unknown = set(row) - set(_FIELDS)
			if unknown:
				raise ValidationError(f"{where}: unknown field {sorted(unknown)[0]}.")
			if row.get("rule_type") not in _TYPES:
				raise ValidationError(f"{where}.rule_type must be one of: {', '.join(_TYPES)}.")
			if row.get("target_type") not in _TARGETS:
				raise ValidationError(f"{where}.target_type must be one of: {', '.join(_TARGETS)}.")
			for key in ("match_value", "attribute", "target"):
				if key in row and not isinstance(row[key], str):
					raise ValidationError(f"{where}.{key} must be a string.")
			if "priority" in row and (isinstance(row["priority"], bool) or not isinstance(row["priority"], int)):
				raise ValidationError(f"{where}.priority must be an integer.")
			if "enabled" in row and not isinstance(row["enabled"], bool):
				raise ValidationError(f"{where}.enabled must be a boolean.")

	def references(self, manifest):
		refs = [("WhatsAppGateway", "Gateway", manifest.name)]
		for row in manifest.spec["rules"]:
			if row["target_type"] == "agent" and row.get("target") and row.get("enabled", True):
				refs.append(("Agent", "Agent", row["target"]))
		return refs

	# --- solution names ---------------------------------------------------------

	def _resolved(self, rows: list[dict]) -> list[dict]:
		"""Rows with solution targets turned from manifest names into document names (unknown ones stay as written)."""
		out = []
		for row in rows:
			row = dict(row)
			if row["target_type"] == "solution" and row.get("target"):
				row["target"] = ledger.docname_of("Solution", row["target"]) or row["target"]
			out.append(row)
		return out

	def issues(self, manifest, siblings=frozenset()):
		from huf.ai.channels.automation.rules import _rule_error

		found = []
		for i, row in enumerate(manifest.spec["rules"]):
			if not row.get("enabled", True):
				continue
			check = _as_row(row)
			pending = row["target_type"] == "solution" and ("Solution", row.get("target")) in siblings
			if pending:
				check["target_type"] = "human"  # the solution is created in this request; its checks run at apply
			elif row["target_type"] == "solution":
				check = self._resolved([check])[0]
			message = _rule_error(check)
			if message:
				found.append({"path": f"/spec/rules/{i}", "code": "routing_rule.invalid", "message": f"{manifest.label}: rule {i + 1}: {message}", "severity": "error"})
		return found

	# --- diff -------------------------------------------------------------------

	def _live_rows(self, live) -> list[dict]:
		return [{f: r.get(f) for f in _FIELDS} for r in sorted(live.get("routing_rules") or [], key=lambda r: r.idx or 0)]

	def _desired_rows(self, manifest) -> list[dict]:
		return self._resolved([_as_row(r) for r in manifest.spec["rules"]])

	def create_changes(self, manifest):
		return [{"field": "rules", "from": [], "to": [f"{r['rule_type']} -> {r['target_type']}" for r in manifest.spec["rules"]]}]

	def diff(self, live, manifest):
		have, want = self._live_rows(live), self._desired_rows(manifest)
		if differ.project_rows(have, _FIELDS) == differ.project_rows(want, _FIELDS):
			return []
		label = lambda r: f"{r['rule_type']}:{r.get('match_value') or r.get('attribute') or '*'} -> {r['target_type']}"  # noqa: E731
		return [{"field": "rules", "from": [label(r) for r in have], "to": [label(r) for r in want]}]

	# --- writes -----------------------------------------------------------------

	def _save(self, gateway: str, manifest) -> None:
		from huf.ai.channels.automation import rules_api

		if not frappe.db.exists("Gateway", gateway):
			raise ValidationError(f"{manifest.label}: gateway '{gateway}' does not exist.")
		rows = [{**r, "enabled": 1 if r["enabled"] else 0} for r in self._desired_rows(manifest)]
		rules_api.save_rules(gateway, rows)

	def create(self, manifest):
		self._save(manifest.name, manifest)
		return frappe.get_doc("Gateway", manifest.name)

	def update(self, doc, manifest):
		self._save(doc.name, manifest)
		return frappe.get_doc("Gateway", doc.name)

	def delete(self, docname):
		from huf.ai.channels.automation import rules_api

		rules_api.save_rules(docname, [])


APPLIERS = (RoutingRulesApplier,)
