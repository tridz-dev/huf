# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document

MODEL_INHERIT = "Use provider default"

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
		self._sync_price_source()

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

	def _sync_price_source(self):
		"""Keep ``price_source`` and the legacy ``use_custom_pricing`` flag consistent.

		Older API clients only know the checkbox: turning it on (with the source
		still inheriting or Automatic) means Custom. A blank source inherits.
		"""
		source = self.get("price_source") or MODEL_INHERIT
		flag_changed = not self.is_new() and self.has_value_changed("use_custom_pricing")
		source_changed = not self.is_new() and self.has_value_changed("price_source")
		if self.get("use_custom_pricing") and source != "Custom" and (
			(self.is_new() and source in (MODEL_INHERIT, "Automatic"))
			or (flag_changed and not source_changed)
		):
			# The legacy checkbox was ticked while the source stayed unchanged.
			source = "Custom"
		elif source == "Custom" and not self.get("use_custom_pricing") and flag_changed and not source_changed:
			# The legacy checkbox was switched off while the source stayed on Custom.
			source = MODEL_INHERIT
		self.price_source = source
		self.use_custom_pricing = 1 if source == "Custom" else 0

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

	conditions = ["IFNULL(disabled, 0) = 0", "(model_name LIKE %(txt)s OR name LIKE %(txt)s)"]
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


@frappe.whitelist()
def get_effective_pricing(model_name: str) -> dict:
	"""Return the pricing Huf would apply to runs of this AI Model.

	Rates are USD per 1M tokens. ``source`` is one of "custom", "genai_prices",
	"litellm", "local_no_pricing" or "none" (unpriced). ``litellm_rates`` and
	``genai_rates`` are always computed (None when that list does not know the
	model) so the UI can compare sources; ``genai_stale`` is true when the
	genai-prices list was not synced in the last 14 days (Automatic then uses
	LiteLLM).
	"""
	frappe.has_permission("AI Model", "read", model_name, throw=True)

	from huf.ai import cost_calculator as cc

	model_meta = cc.get_model_price_meta(model_name)
	price_source = model_meta["price_source"]
	from huf.ai.cost_calculator import price_source as ps

	level = model_meta.get("price_source_level") or "global"
	provider, brand = model_meta.get("provider"), model_meta.get("brand")

	litellm_name = model_name
	try:
		from huf.ai.providers.litellm import _normalize_model_name

		litellm_name = _normalize_model_name(model_name, provider or "", brand=brand)
	except Exception:
		pass

	litellm_rates = cc.get_litellm_rates(litellm_name, model_name)
	pricing = cc.get_model_pricing(model_name)
	custom_rates = cc.get_custom_rates(pricing)

	from huf.ai import price_sync

	genai_found = price_sync.get_genai_entry(model_name, provider, brand, extra_names=(litellm_name,))
	genai_rates = genai_found["rates"] if genai_found else None
	sync_meta = price_sync.get_sync_meta()
	genai_fresh = bool(sync_meta.get("fresh"))

	modelsdev_rates = price_sync.get_modelsdev_rates(model_name, provider, brand, extra_names=(litellm_name,))
	modelsdev_meta = price_sync.get_modelsdev_meta()
	modelsdev_fresh = bool(modelsdev_meta.get("fresh"))

	available = {"genai_prices": genai_rates, "litellm": litellm_rates, "models_dev": modelsdev_rates}
	source, rates = "none", None
	if custom_rates is not None:
		source, rates = "custom", custom_rates
	else:
		for candidate in cc.price_list_order(price_source, genai_fresh, modelsdev_fresh):
			if available[candidate] is not None:
				source, rates = candidate, available[candidate]
				break
	if rates is None:
		if cc._is_local_model(model_name) or litellm_name.startswith(("ollama/", "ollama_chat/")):
			source = "local_no_pricing"
			rates = {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0}
		else:
			source = "none"
			rates = {"input": None, "output": None, "cache_read": None, "cache_write": None}

	if source == "custom":
		version = "custom"
	elif source == "genai_prices":
		version = price_sync.pricing_version(sync_meta)
	elif source == "models_dev":
		version = price_sync.modelsdev_pricing_version(modelsdev_meta)
	else:
		version = cc._litellm_pricing_version()

	synced_at = None
	if source == "genai_prices":
		synced_at = sync_meta.get("last_synced_at")
	elif source == "models_dev":
		synced_at = modelsdev_meta.get("last_synced_at")

	discount_rule = None
	try:
		from huf.ai.cost_calculator import discounts

		discount_rule = discounts.resolve_discount(provider, model_name)
	except Exception:
		pass

	return {
		"source": source,
		"resolution_path": cc.describe_resolution_path(price_source, source, genai_fresh, modelsdev_fresh),
		"synced_at": str(synced_at) if synced_at else None,
		"discount_rule": discount_rule,
		"rates": rates,
		"litellm_rates": litellm_rates,
		"pricing_version": version,
		"price_source": price_source,
		"effective_price_source": price_source,
		"price_source_level": level,
		"price_source_provider": model_meta.get("price_source_provider"),
		"price_source_inherited": ps.inherited_text(
			{"effective": price_source, "level": level, "provider": model_meta.get("price_source_provider")}
		),
		"custom_rates": custom_rates,
		"genai_rates": genai_rates,
		"genai_tiered": bool(genai_found and genai_found["tiered"]),
		"genai_tier_threshold": genai_found["threshold"] if genai_found else None,
		"genai_synced_at": sync_meta.get("last_synced_at"),
		"genai_stale": not genai_fresh,
		"genai_status": sync_meta.get("last_status"),
		"modelsdev_rates": modelsdev_rates,
		"modelsdev_synced_at": modelsdev_meta.get("last_synced_at"),
		"modelsdev_stale": not modelsdev_fresh,
		"modelsdev_status": modelsdev_meta.get("last_status"),
		"litellm_version": cc._litellm_version(),
		"custom_overrides_litellm": bool(custom_rates is not None and litellm_rates is not None),
	}
