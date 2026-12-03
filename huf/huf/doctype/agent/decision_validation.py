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
	"""Advise mode is only allowed on the surfaces that support it."""
	from huf.ai.decision.binding import ADVISE_SURFACES

	for row in agent.get("decision_bindings", []):
		if row.mode == "Advise" and row.surface not in ADVISE_SURFACES:
			frappe.throw(
				_("Advise mode is not supported on surface '{0}'. Supported surfaces are: {1}").format(
					row.surface, ", ".join(sorted(ADVISE_SURFACES))
				),
				title=_("Invalid Decision Surface for Advise Mode"),
			)
