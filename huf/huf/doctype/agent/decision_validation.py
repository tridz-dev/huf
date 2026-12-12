"""Decision Runtime checks run when an Agent is saved."""

import frappe
from frappe import _


def reject_decision_only_models(agent) -> None:
	"""Decision-only AI Models cannot be the agent's chat or summary model."""
	from huf.huf.doctype.ai_model.ai_model import is_decision_only_model

	for fieldname, label in (("model", _("Model")), ("summary_model", _("Summary Model"))):
		docname = agent.get(fieldname)
		if docname and is_decision_only_model(docname):
			frappe.throw(
				_("AI Model '{0}' only supports the Decision modality and cannot be used as the {1}.").format(
					docname, label
				),
				title=_("Invalid Model Capability"),
			)


def validate_decision_bindings(agent) -> None:
	"""Advise mode only where supported; bound policies must exist and be runnable by the saver."""
	_validate_advise_modes(agent)
	validate_binding_policies(agent)


def _validate_advise_modes(agent) -> None:
	from huf.ai.decision.binding import ADVISE_SURFACES

	for row in agent.get("decision_bindings", []):
		if row.mode == "Advise" and row.surface not in ADVISE_SURFACES:
			frappe.throw(
				_("Advise mode is not supported on surface '{0}'. Supported surfaces are: {1}").format(
					row.surface, ", ".join(sorted(ADVISE_SURFACES))
				),
				title=_("Invalid Decision Surface for Advise Mode"),
			)


def validate_binding_policies(agent) -> None:
	"""Refuse a binding to a policy that does not exist or that the saving user cannot run."""
	from huf.permissions import has_capability

	user = frappe.session.user
	for row in agent.get("decision_bindings", []):
		if not row.policy or not row.get("enabled", 1) or row.mode == "Off":
			continue
		if not frappe.db.exists("Decision Policy", row.policy):
			frappe.throw(
				_("Decision Policy '{0}' for surface '{1}' does not exist.").format(row.policy, row.surface),
				title=_("Invalid Decision Binding"),
			)
		if user != "Administrator" and not has_capability(user, "decision.run"):
			frappe.throw(
				_("You need the decision.run capability to bind policy '{0}'.").format(row.policy),
				frappe.PermissionError,
			)
