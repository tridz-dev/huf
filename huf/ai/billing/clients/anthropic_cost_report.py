# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Anthropic cost report: ``GET /v1/organizations/cost_report``.

Verified 2026-12-12 (docs/plans/billed-cost-and-discounts.md, section 9): ``starting_at``
(RFC 3339, required), ``ending_at``, ``bucket_width`` (only ``1d``), ``group_by[]``
(description, workspace_id), ``limit`` (1-31), ``page``; response ``data[]`` buckets with
``results[]`` whose ``amount`` is a decimal string in the lowest currency unit (cents),
``currency`` "USD", ``model``, ``token_type``, ``cost_type``, ``service_tier``,
``workspace_id``; pagination via ``has_more`` / ``next_page``.

TODO(unverified): the docs example authenticates with ``Authorization: Bearer``; whether an
admin key (``sk-ant-admin...``) is required, and whether ``x-api-key`` is the right header,
could not be confirmed. ``AUTH_STYLE`` selects between them (site config
``huf_anthropic_auth_style``: "bearer" or "x-api-key"). Confirm live.
TODO(unverified): this page is marked [Legacy]; the replacement is
``/v1/organizations/analytics/cost``. All paths and params live in this module so switching is
one edit once the replacement is verified live.
The ``anthropic-version`` header is configurable: account field, then site config
``huf_anthropic_version``, then ``DEFAULT_ANTHROPIC_VERSION`` (the value shown in the docs example).
"""

from datetime import date, datetime, time, timezone

from huf.ai.billing.clients.base import BaseBillingClient, FetchResult, to_float

DEFAULT_ANTHROPIC_VERSION = "2026-10-21"
AUTH_STYLE = "bearer"  # TODO(unverified)
PAGE_LIMIT = 31


class AnthropicCostReportClient(BaseBillingClient):
	name = "Anthropic cost report"
	base_url = "https://api.anthropic.com"
	path = "/v1/organizations/cost_report"  # TODO: legacy; replacement /v1/organizations/analytics/cost

	def __init__(self, api_key: str, *, anthropic_version: str | None = None, auth_style: str | None = None, **kwargs):
		super().__init__(api_key, **kwargs)
		self.anthropic_version = (anthropic_version or "").strip() or DEFAULT_ANTHROPIC_VERSION
		self.auth_style = (auth_style or AUTH_STYLE).lower()

	def headers(self) -> dict:
		headers = {"anthropic-version": self.anthropic_version}
		if self.auth_style == "x-api-key":
			headers["x-api-key"] = self._api_key
		else:
			headers["Authorization"] = f"Bearer {self._api_key}"
		return headers

	@staticmethod
	def _rfc3339(day: date) -> str:
		return datetime.combine(day, time.min, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

	def build_params(self, start: date, end: date, page: str | None) -> dict:
		params = {
			"starting_at": self._rfc3339(start),
			"ending_at": self._rfc3339(end),
			"bucket_width": "1d",
			"group_by[]": ["description", "workspace_id"],
			"limit": PAGE_LIMIT,
		}
		if page:
			params["page"] = page
		return params

	def parse_page(self, payload: dict, result: FetchResult) -> None:
		for bucket in payload.get("data") or []:
			if not isinstance(bucket, dict) or not str(bucket.get("starting_at") or ""):
				result.skipped += 1
				continue
			day = str(bucket["starting_at"])[:10]
			for item in bucket.get("results") or []:
				if not isinstance(item, dict):
					result.skipped += 1
					continue
				cents = to_float(item.get("amount"))
				if cents is None or str(item.get("currency") or "USD").upper() != "USD":
					result.skipped += 1
					continue
				scope = item.get("workspace_id") or ""
				if self.scope and scope != self.scope:
					continue
				line_item = " / ".join(
					str(item[k]) for k in ("cost_type", "token_type", "service_tier") if item.get(k)
				) or str(item.get("description") or "")
				result.rows.append(
					{
						"date": day,
						"model": item.get("model") or None,
						"scope": scope,
						"line_item": line_item,
						"amount": cents / 100.0,  # amounts are in cents
						"currency": "USD",
						"input_tokens": 0,
						"output_tokens": 0,
						"cached_tokens": 0,
						"requests": 0,
					}
				)
