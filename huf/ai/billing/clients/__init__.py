# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Provider billing clients. Each one turns a provider admin API into normalized daily cost rows."""

from huf.ai.billing.clients.anthropic_cost_report import AnthropicCostReportClient
from huf.ai.billing.clients.base import BillingClientError, FetchResult
from huf.ai.billing.clients.openai_costs import OpenAICostsClient

CLIENTS = {
	"OpenAI Costs": OpenAICostsClient,
	"Anthropic Cost Report": AnthropicCostReportClient,
}


def get_client(billing_api: str, api_key: str, **options):
	cls = CLIENTS.get(billing_api)
	if cls is None:
		raise BillingClientError(f"Unsupported billing API: {billing_api}")
	return cls(api_key, **options)


__all__ = ["CLIENTS", "AnthropicCostReportClient", "BillingClientError", "FetchResult", "OpenAICostsClient", "get_client"]
