# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document

MODEL_MODALITY_OPTIONS = {
	"Text",
	"Image",
	"Text-to-Speech",
	"Transcription",
	"Embeddings",
	"Vision",
	"OCR",
	"Speech-to-Speech",
	"Decision",
}


class AIModel(Document):
	def validate(self):
		"""Validate modalities and that both input and output prices are set when custom pricing is enabled."""
		self._validate_modalities()

		if not self.get("use_custom_pricing"):
			return

		input_price = self.get("input_cost_per_1m_tokens")
		output_price = self.get("output_cost_per_1m_tokens")

		# If one is set but not the other, throw a clear validation error
		if (input_price is not None and input_price != 0) and (output_price is None or output_price == 0):
			frappe.throw(
				_("Custom pricing is enabled. Please also set 'Output Cost per 1M Tokens'.")
			)
		if (output_price is not None and output_price != 0) and (input_price is None or input_price == 0):
			frappe.throw(
				_("Custom pricing is enabled. Please also set 'Input Cost per 1M Tokens'.")
			)

	def _validate_modalities(self):
		"""Normalize and validate the comma-separated modalities value."""
		modalities = self.get("modalities") or ""
		if not modalities:
			return

		items = [m.strip() for m in modalities.split(",") if m and m.strip()]
		invalid = [m for m in items if m not in MODEL_MODALITY_OPTIONS]
		if invalid:
			frappe.throw(
				_(
					"Invalid modality value(s): {0}. Allowed values are: {1}."
				).format(", ".join(invalid), ", ".join(sorted(MODEL_MODALITY_OPTIONS)))
			)

		# Store as a normalized comma-separated string (no spaces so FIND_IN_SET matches cleanly)
		self.modalities = ",".join(items)

	def on_update(self):
		"""Invalidate Redis pricing cache so the next request picks up fresh data."""
		from huf.ai.cost_calculator import invalidate_model_pricing_cache

		invalidate_model_pricing_cache(self.name)


def is_decision_only_model(ai_model_name_or_doc) -> bool:
	"""Return True if an AI Model's parsed modality set is exactly {"Decision"}.

	Accepts either an ``AI Model`` docname (str) or an already-loaded document
	(anything exposing a ``modalities`` attribute, e.g. via ``.get()``).
	Uses the same comma-separated parsing as ``_validate_modalities`` /
	``Agent._validate_advanced_models._has_modality``. A blank/missing
	``modalities`` value returns False, so existing models with no modality
	set (or any other modality) are unaffected.
	"""
	if isinstance(ai_model_name_or_doc, str):
		modalities = frappe.db.get_value("AI Model", ai_model_name_or_doc, "modalities") or ""
	else:
		modalities = getattr(ai_model_name_or_doc, "modalities", None) or ""

	items = {m.strip() for m in modalities.split(",") if m and m.strip()}
	return items == {"Decision"}


def get_first_non_decision_model(provider=None, order_by="creation asc"):
	"""Return the first ``AI Model`` name that is not Decision-only, or None.

	Use this wherever code needs "any model" as a default or a fixture. A bare
	first-row lookup on AI Model can return the seeded Decision-only model,
	which an Agent refuses as its Model.
	"""
	filters = {"provider": provider} if provider else {}
	for row in frappe.get_all("AI Model", filters=filters, fields=["name", "modalities"], order_by=order_by):
		if not is_decision_only_model(row):
			return row.name
	return None


@frappe.whitelist()
def get_models_by_modality(doctype, txt, searchfield, start, page_len, filters):
	"""
	Link field query for AI Model with modality filtering.

	Supports Frappe link query signature.

	Expected filters:
	- modality (str): one of the configured modality options
	- provider (optional): AI Provider name (DocType link) to further restrict
	"""
	if isinstance(filters, str):
		filters = json.loads(filters) if filters else {}

	filters = filters or {}
	modality = filters.get("modality")
	provider = filters.get("provider")

	if not modality:
		frappe.throw(_("Missing required filter: modality"))

	if modality not in MODEL_MODALITY_OPTIONS:
		frappe.throw(_("Invalid modality: {0}").format(modality))

	conditions = ["(model_name LIKE %(txt)s OR name LIKE %(txt)s)"]
	params = {
		"txt": f"%{txt or ''}%",
		"modality": modality,
		"start": int(start or 0),
		"page_len": int(page_len or 20),
	}

	# Modalities are stored as a comma-separated list; use FIND_IN_SET for multi-select matching.
	if modality == "Text":
		# Legacy rows with no modality were created as chat models; keep them pickable.
		conditions.append("(FIND_IN_SET(%(modality)s, IFNULL(modalities, '')) > 0 OR IFNULL(modalities, '') = '')")
	else:
		conditions.append("FIND_IN_SET(%(modality)s, IFNULL(modalities, '')) > 0")

	if provider:
		conditions.append("provider = %(provider)s")
		params["provider"] = provider

	return frappe.db.sql(
		f"""
		SELECT name, model_name
		FROM `tabAI Model`
		WHERE {" AND ".join(conditions)}
		ORDER BY modified DESC
		LIMIT %(start)s, %(page_len)s
		""",
		params,
	)


def reject_decision_only_model(ai_model_doc, model: str, entry_point: str) -> None:
	"""Refuse to send a Decision-only AI Model through a chat/generation call."""
	if ai_model_doc is None or not is_decision_only_model(ai_model_doc):
		return
	from huf.ai.providers.unavailable import ProviderUnavailableError

	raise ProviderUnavailableError(
		f"Model '{model}' is configured for Decision use only and cannot be used for chat/generation. "
		"This is a deployment configuration issue. Contact your administrator.",
		log_message=f"Decision-only model '{model}' reached chat path ({entry_point})",
	)
