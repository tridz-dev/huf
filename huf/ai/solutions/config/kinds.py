# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``Solution`` config kind: a named job on a gateway, with its entry points, target and status.

``metadata.name`` is the natural key. A Solution's own document name is generated, so the engine finds the document
through the ledger (``Applier.locate``): a retried apply updates the solution it created instead of adding a second one.
``spec.title`` defaults to the name. ``spec.entry_points`` is the complete set of Gateway Bindings of the solution on
``spec.gateway``; ``spec.target`` is the agent or flow that answers; ``spec.status`` is ``Live`` or ``Paused``.

Every write goes through the solutions write API (``solutions.crud``), so its checks run unchanged. Plan reports the
go-live preconditions (an answering target, and an entry point unless the purpose needs none) as ``issues`` instead of
failing halfway through an apply. Gate: ``system.integrations.manage`` or an admin role, as for the Solutions screens.
"""

from __future__ import annotations

import frappe

from huf.ai.solutions import intents
from huf.ai.solutions.config import entries
from huf.api.v1.config import differ, ledger
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.errors import RefusedError
from huf.api.v1.config.schemas import FieldSpec
from huf.api.v1.errors import ValidationError

STR, BOOL = FieldSpec("str"), FieldSpec("bool")
_TARGET_FIELD = {"Agent": "primary_agent", "Flow": "primary_flow"}


def _call(fn, *args):
	"""Run a solutions write API function; its `{"error": {...}}` result becomes a coded refusal."""
	result = fn(*args)
	if isinstance(result, dict) and isinstance(result.get("error"), dict):
		raise RefusedError(result["error"].get("message") or result["error"].get("code") or "Refused.", code=result["error"].get("code") or "validation_error")
	return result


class SolutionApplier(Applier):
	kind = "Solution"
	doctype = "Solution"
	scalars = {
		"title": STR,
		"purpose": FieldSpec("str", intents.PURPOSES),
		"description": STR,
		"test_mode": BOOL,
		"status": FieldSpec("str", ("Live", "Paused")),
	}

	# --- identity and permission --------------------------------------------

	def locate(self, name):
		docname = ledger.docname_of(self.kind, name)
		return docname if docname and frappe.db.exists(self.doctype, docname) else None

	def check_permission(self, action, manifest=None, doc=None):
		from huf.ai.whatsapp.management import _can_manage_integrations

		return bool(_can_manage_integrations())

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return super().allowed_keys() | {"gateway", "target", "entry_points"}

	def extra_schema_properties(self):
		return {
			"gateway": {"type": "string", "description": "The gateway the entry points belong to (a WhatsAppGateway name)."},
			"target": {
				"type": "object", "description": "The agent or flow that answers.",
				"properties": {"type": {"type": "string", "enum": ["Agent", "Flow"]}, "name": {"type": "string"}},
				"required": ["type", "name"], "additionalProperties": False,
			},
			"entry_points": {
				"type": "array", "description": "The complete set of entry points. Identity is match_type plus the sorted match_values.",
				"items": {
					"type": "object", "required": ["match_type"], "additionalProperties": False,
					"properties": {
						"match_type": {"type": "string", "enum": list(entries.MATCH_TYPES)},
						"match_values": {"type": "array", "items": {"type": "string"}},
						"priority": {"type": "integer"}, "cap_per_day": {"type": "integer"},
						"allow_first_message": {"type": "boolean"}, "is_enabled": {"type": "boolean"},
						"scope_override": {"type": "string", "enum": ["", "Only approved contacts", "Allow list"]},
					},
				},
			},
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		if not isinstance(spec.get("gateway"), str) or not spec["gateway"].strip():
			raise ValidationError(f"{label}: spec.gateway is required.")
		target = spec.get("target")
		if target is not None:
			if not isinstance(target, dict) or set(target) - {"type", "name"}:
				raise ValidationError(f"{label}: spec.target must be an object with type and name.")
			if target.get("type") not in _TARGET_FIELD or not isinstance(target.get("name"), str) or not target["name"].strip():
				raise ValidationError(f"{label}: spec.target needs type Agent or Flow and a name.")
		if "entry_points" in spec:
			entries.validate(label, spec["entry_points"])
		if spec.get("status") == "Live" and spec.get("test_mode"):
			raise ValidationError(f"{label}: a solution in test_mode cannot be Live.")

	def references(self, manifest):
		spec = manifest.spec
		refs = [("WhatsAppGateway", "Gateway", spec["gateway"])]
		if spec.get("target"):
			kind = spec["target"]["type"]
			refs.append((kind, "Agent" if kind == "Agent" else "Flow Definition", spec["target"]["name"]))
		return refs

	def issues(self, manifest, siblings=frozenset()):
		"""Go-live preconditions, reported at plan time."""
		spec = manifest.spec
		if spec.get("status") != "Live":
			return []
		found = []
		if not spec.get("target"):
			found.append({"path": "/spec/target", "code": "solution.no_target", "severity": "error",
				"message": f"{manifest.label}: a live solution needs an answering agent or flow."})
		intent = intents.get_intent(spec.get("purpose") or "custom")
		if not (intent and intent["entry"] == "none") and not any(e.get("is_enabled", True) for e in spec.get("entry_points") or []):
			found.append({"path": "/spec/entry_points", "code": "solution.no_entry_point", "severity": "error",
				"message": f"{manifest.label}: add at least one enabled entry point before going live."})
		return found

	# --- desired state and diff ---------------------------------------------

	def _target_fields(self, manifest) -> dict:
		target = manifest.spec.get("target")
		if not target:
			return {}
		field = _TARGET_FIELD[target["type"]]
		return {"primary_target_type": target["type"], field: target["name"]}

	def _purpose(self, manifest, live=None) -> str:
		return manifest.spec.get("purpose") or (live.purpose if live else "custom")

	def desired_scalars(self, manifest):
		return {"title": manifest.name, **super().desired_scalars(manifest)}

	def create_changes(self, manifest):
		changes = super().create_changes(manifest)
		if manifest.spec.get("target"):
			changes.append({"field": "target", "from": None, "to": manifest.spec["target"]})
		want = entries.desired(manifest.spec, self._purpose(manifest))
		if want:
			changes.append({"field": "entry_points", "from": [], "to": list(want)})
		return changes

	def diff(self, live, manifest):
		desired = self.desired_scalars(manifest)
		if "title" not in manifest.spec:
			desired.pop("title")  # the name is only the title on create; a renamed title is the owner's to keep
		changes = differ.diff_scalars(live, desired)
		target = manifest.spec.get("target")
		if target:
			have = {"type": live.primary_target_type, "name": live.get(_TARGET_FIELD.get(live.primary_target_type or "", "name"))}
			if have != target:
				changes.append({"field": "target", "from": have if have["type"] else None, "to": target})
		if "entry_points" in manifest.spec:
			moved = entries.diff(entries.live_entries(live.name), entries.desired(manifest.spec, self._purpose(manifest, live)))
			if moved:
				changes.append({"field": "entry_points", "from": None, "to": None, "entries": moved})
		return changes

	# --- writes ---------------------------------------------------------------

	def _entry_payload(self, row: dict) -> dict:
		return {k: row[k] for k in ("match_type", "match_values", "cap_per_day", "allow_first_message", "is_enabled", "scope_override") if k in row}

	def create(self, manifest):
		from huf.ai.solutions import crud

		spec = manifest.spec
		want = entries.desired(spec, self._purpose(manifest))
		payload = {
			"title": spec.get("title") or manifest.name, "gateway": spec["gateway"],
			"mode": "existing" if spec.get("target") else "intent",
			"purpose": spec.get("purpose") or "custom", "test_mode": bool(spec.get("test_mode")),
			"entries": [self._entry_payload(r) for r in want.values()],
		}
		if spec.get("description"):
			payload["description"] = spec["description"]
		if spec.get("target"):
			payload["existing_target"] = spec["target"]
		_call(crud.create_solution_unkeyed, payload)
		name = frappe.db.get_value("Solution", {"title": payload["title"]})
		doc = frappe.get_doc("Solution", name)
		self._finish(doc, manifest)
		return frappe.get_doc("Solution", name)

	def update(self, doc, manifest):
		from huf.ai.solutions import crud

		spec = manifest.spec
		if spec.get("status") == "Paused" and doc.status == "Live":
			_call(crud.pause_solution, doc.name)  # first, so the last entry point can be removed
		fields = {}
		for key, value in {**self.desired_scalars(manifest), **self._target_fields(manifest)}.items():
			if key == "title" and "title" not in spec:
				continue
			if key in ("status",):
				continue
			if differ.norm(doc.get(key)) != differ.norm(value):
				fields[key] = value
		if fields:
			_call(crud.update_solution, doc.name, fields)
		self._finish(frappe.get_doc("Solution", doc.name), manifest)
		return frappe.get_doc("Solution", doc.name)

	def _finish(self, doc, manifest) -> None:
		"""Entry points to the declared set, then the status (going live last, once the preconditions hold)."""
		from huf.ai.solutions import crud

		spec = manifest.spec
		if "entry_points" in spec:
			live = entries.live_entries(doc.name)
			want = entries.desired(spec, doc.purpose)
			for key, row in want.items():
				fields = self._entry_payload(row) | {"priority": row["priority"], "gateway": row["gateway"]}
				if key not in live:
					_call(crud.save_entry_point, doc.name, fields)
				elif entries.diff({key: live[key]}, {key: row}):
					_call(crud.save_entry_point, doc.name, {**fields, "name": live[key]["name"]})
			for key, row in live.items():
				if key not in want:
					_call(crud.delete_entry_point, row["name"])
		if spec.get("status") == "Live":
			state = frappe.db.get_value("Solution", doc.name, ["status", "test_mode"], as_dict=True)
			if state.status != "Live" or state.test_mode:
				_call(crud.go_live, doc.name)

	def delete(self, docname):
		for binding in frappe.get_all("Gateway Binding", filters={"solution": docname}, pluck="name"):
			frappe.delete_doc("Gateway Binding", binding, ignore_permissions=True)
		frappe.delete_doc("Solution", docname, ignore_permissions=True)


APPLIERS = (SolutionApplier,)
