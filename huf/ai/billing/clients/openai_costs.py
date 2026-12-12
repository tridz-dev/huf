# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""OpenAI organization costs: ``GET /v1/organization/costs``.

Verified 2026-12-12 against the API reference (see docs/plans/billed-cost-and-discounts.md,
section 9): Bearer admin key; ``start_time`` (unix s, required), ``end_time``,
``bucket_width`` (only ``1d``), ``group_by[]``, ``limit`` (1-180), ``page``;
response ``data[]`` buckets with ``results[].amount.{value,currency}``, ``line_item``,
``project_id``; pagination via ``has_more`` / ``next_page``.

TODO(unverified): the docs do not state whether ``amount.value`` is dollars or cents (the
example 0.06 suggests dollars). ``AMOUNT_DIVISOR`` is 1 (dollars) until confirmed with a live
call. Rows whose currency is not "usd" are skipped.
TODO(unverified): ``line_item`` is treated as "<model>[, <kind>]" to derive the model label;
confirm the format live. Token counts come from ``/v1/organization/usage/completions`` and are
not fetched in phase 1.
"""

from datetime import date, datetime, time, timezone

from huf.ai.billing.clients.base import BaseBillingClient, FetchResult, to_float

AMOUNT_DIVISOR = 1.0  # TODO(unverified): dollars (1) vs cents (100)
PAGE_LIMIT = 180


def _model_from_line_item(line_item: str | None) -> str | None:
	if not line_item:
		return None
	return str(line_item).split(",")[0].strip() or None


class OpenAICostsClient(BaseBillingClient):
	name = "OpenAI costs"
	base_url = "https://api.openai.com"
	path = "/v1/organization/costs"

	def headers(self) -> dict:
		return {"Authorization": f"Bearer {self._api_key}"}

	def build_params(self, start: date, end: date, page: str | None) -> dict:
		params = {
			"start_time": int(datetime.combine(start, time.min, tzinfo=timezone.utc).timestamp()),
			"end_time": int(datetime.combine(end, time.min, tzinfo=timezone.utc).timestamp()),
			"bucket_width": "1d",
			"group_by[]": ["line_item", "project_id"],
			"limit": PAGE_LIMIT,
		}
		if self.scope:
			params["project_ids[]"] = [self.scope]
		if page:
			params["page"] = page
		return params

	def parse_page(self, payload: dict, result: FetchResult) -> None:
		for bucket in payload.get("data") or []:
			if not isinstance(bucket, dict):
				result.skipped += 1
				continue
			start = to_float(bucket.get("start_time"))
			if start is None:
				result.skipped += 1
				continue
			day = datetime.fromtimestamp(start, tz=timezone.utc).date().isoformat()
			for item in bucket.get("results") or []:
				amount = item.get("amount") if isinstance(item, dict) else None
				value = to_float(amount.get("value")) if isinstance(amount, dict) else None
				currency = str((amount or {}).get("currency") or "").lower() if isinstance(amount, dict) else ""
				if value is None or currency != "usd":
					result.skipped += 1
					continue
				line_item = item.get("line_item") or ""
				result.rows.append(
					{
						"date": day,
						"model": _model_from_line_item(line_item),
						"scope": item.get("project_id") or "",
						"line_item": line_item,
						"amount": value / AMOUNT_DIVISOR,
						"currency": "USD",
						"input_tokens": 0,
						"output_tokens": 0,
						"cached_tokens": 0,
						"requests": 0,
					}
				)
