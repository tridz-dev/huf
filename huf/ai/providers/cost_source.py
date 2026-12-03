"""Honest ``Agent Run.cost_source`` labels.

Huf computes run cost from a price table (custom AI Model pricing, else the LiteLLM
table); providers do not report a cost. Only an explicit provider-sent cost may be
labelled ``provider_reported``.
"""


def resolve_cost_source(model_name, cost, provider_cost=None, _pricing_lookup=None):
	"""Return one of unknown / provider_reported / custom / litellm."""
	if provider_cost is not None:
		return "provider_reported"
	if cost is None:
		return "unknown"
	try:
		if _pricing_lookup is None:
			from huf.ai.cost_calculator import get_model_pricing as _pricing_lookup
		if model_name and _pricing_lookup(model_name) is not None:
			return "custom"
	except Exception:  # noqa: BLE001
		pass
	return "litellm" if cost else "unknown"
