# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Price source hierarchy: Agent Settings (global) -> AI Provider -> AI Model.

The most specific explicit choice wins. A model set to Custom short-circuits every
inherited choice. The resolved value feeds ``lookup.price_list_order``.
"""

import frappe

AUTOMATIC = "Automatic"
CUSTOM = "Custom"
CONCRETE_SOURCES = ("genai-prices", "models.dev", "LiteLLM")
GLOBAL_CHOICES = (AUTOMATIC, *CONCRETE_SOURCES)
PROVIDER_INHERIT = "Use global default"
MODEL_INHERIT = "Use provider default"
PROVIDER_CHOICES = (PROVIDER_INHERIT, *GLOBAL_CHOICES)
MODEL_CHOICES = (MODEL_INHERIT, *GLOBAL_CHOICES, CUSTOM)
LEVELS = ("model", "provider", "global")


def get_global_setting() -> str:
	"""The Agent Settings default price source (Automatic when unset or invalid)."""
	try:
		value = frappe.db.get_single_value("Agent Settings", "default_price_source")
	except Exception:
		return AUTOMATIC
	return value if value in GLOBAL_CHOICES else AUTOMATIC


def resolve_from_settings(
	model_setting: str | None,
	provider_setting: str | None,
	global_setting: str | None,
	custom: bool = False,
	provider: str | None = None,
	model: str | None = None,
) -> dict:
	"""Pure resolution of the three levels (no database access)."""
	global_setting = global_setting if global_setting in GLOBAL_CHOICES else AUTOMATIC
	provider_setting = provider_setting or PROVIDER_INHERIT
	model_setting = model_setting or MODEL_INHERIT
	if custom or model_setting == CUSTOM:
		effective, level = CUSTOM, "model"
	elif model_setting in GLOBAL_CHOICES:
		effective, level = model_setting, "model"
	elif provider_setting in GLOBAL_CHOICES:
		effective, level = provider_setting, "provider"
	else:
		effective, level = global_setting, "global"
	return {
		"effective": effective,
		"level": level,
		"provider": provider,
		"model": model,
		"model_setting": model_setting,
		"provider_setting": provider_setting,
		"global_setting": global_setting,
	}


def resolve_price_source(model: str | None, model_row: dict | None = None) -> dict:
	"""Resolve the price source a model's runs are priced with.

	Returns ``{effective, level, provider, model, model_setting, provider_setting,
	global_setting}`` where ``level`` is model | provider | global.
	"""
	provider = None
	model_setting = None
	custom = False
	if model:
		row = model_row
		if row is None:
			row = frappe.db.get_value(
				"AI Model", model, ["price_source", "use_custom_pricing", "provider"], as_dict=True
			)
		if row:
			provider = row.get("provider")
			model_setting = row.get("price_source")
			custom = bool(row.get("use_custom_pricing"))
	provider_setting = None
	if provider:
		provider_setting = frappe.db.get_value("AI Provider", provider, "price_source")
	return resolve_from_settings(
		model_setting, provider_setting, get_global_setting(), custom=custom, provider=provider, model=model
	)


def inherited_text(info: dict) -> str:
	"""Short description of where the effective source came from (for the price panel)."""
	level = info.get("level")
	if info.get("effective") == CUSTOM:
		return "Custom rates. Provider and global price sources are ignored."
	if level == "model":
		return f"Override on this model: {info['effective']}."
	if level == "provider":
		return f"Inherited from provider {info.get('provider')}: {info['effective']}."
	return f"Inherited from the global default: {info['effective']}."


def count_levels(models) -> dict[str, int]:
	"""How many of ``models`` take their price source from the model, provider or global level."""
	from huf.ai.cost_calculator.lookup import get_model_price_meta

	counts: dict[str, int] = {}
	for name in models:
		level = get_model_price_meta(name).get("price_source_level") or "global"
		counts[level] = counts.get(level, 0) + 1
	return counts
