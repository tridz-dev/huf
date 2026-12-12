# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""OpenAI and Anthropic billing clients against recorded-shape fixtures (no network)."""

import json
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.billing.clients import (  # noqa: E402
	AnthropicCostReportClient,
	BillingClientError,
	OpenAICostsClient,
	get_client,
)
from huf.ai.billing.clients import anthropic_cost_report as acr  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "billing")
KEY = "sk-admin-SECRET-123"
START, END = date(2026, 12, 10), date(2026, 12, 13)


def fixture(name):
	with open(os.path.join(FIX, name)) as fh:
		return json.load(fh)


class Resp:
	def __init__(self, status=200, body=None, headers=None):
		self.status_code = status
		self._body = body
		self.headers = headers or {}

	def json(self):
		if self._body is None:
			raise ValueError("no json")
		return self._body


class FakeHTTP:
	"""Replays queued responses (or raises queued exceptions) and records calls."""

	def __init__(self, *queue):
		self.queue = list(queue)
		self.calls = []

	def __call__(self, url, headers=None, params=None, timeout=None):
		self.calls.append({"url": url, "headers": dict(headers or {}), "params": dict(params or {})})
		item = self.queue.pop(0)
		if isinstance(item, Exception):
			raise item
		return item


def make(cls, http, **kw):
	sleeps = []
	client = cls(KEY, http_get=http, sleep=sleeps.append, **kw)
	client.sleeps = sleeps
	return client


class TestOpenAI(unittest.TestCase):
	def client(self, *queue, **kw):
		http = FakeHTTP(*queue)
		return make(OpenAICostsClient, http, **kw), http

	def test_pagination_amounts_and_skips(self):
		client, http = self.client(Resp(200, fixture("openai_costs_page1.json")), Resp(200, fixture("openai_costs_page2.json")))
		result = client.fetch(START, END)
		self.assertEqual(len(http.calls), 2)
		self.assertNotIn("page", http.calls[0]["params"])
		self.assertEqual(http.calls[1]["params"]["page"], "page_abc")
		self.assertEqual(http.calls[0]["params"]["bucket_width"], "1d")
		self.assertEqual(http.calls[0]["params"]["start_time"], 1796860800)
		self.assertEqual(http.calls[0]["headers"]["Authorization"], f"Bearer {KEY}")
		amounts = [(r["date"], r["model"], r["amount"]) for r in result.rows]
		self.assertEqual(
			amounts,
			[
				("2026-12-10", "gpt-4.1-mini-2025-04-14", 0.06),
				("2026-12-10", "gpt-4.1-mini-2025-04-14", 0.02),
				("2026-12-12", "gpt-4.1", 1.5),
			],
		)
		self.assertEqual(result.skipped, 3)  # eur row, amount without value, non-dict

	def test_empty_buckets(self):
		client, _ = self.client(Resp(200, {"data": [{"start_time": 1765497600, "results": []}], "has_more": False}))
		result = client.fetch(START, END)
		self.assertEqual((result.rows, result.skipped), ([], 0))

	def test_scope_filters_project(self):
		client, http = self.client(Resp(200, {"data": [], "has_more": False}), scope="proj_9")
		client.fetch(START, END)
		self.assertEqual(http.calls[0]["params"]["project_ids[]"], ["proj_9"])

	def test_retry_on_429_then_success_honours_retry_after(self):
		client, http = self.client(Resp(429, {"error": {"message": "slow"}}, {"Retry-After": "3"}), Resp(200, {"data": [], "has_more": False}))
		client.fetch(START, END)
		self.assertEqual(len(http.calls), 2)
		self.assertEqual(client.sleeps, [3.0])

	def test_retry_on_network_error_then_give_up(self):
		client, http = self.client(OSError("down"), OSError("down"), OSError("down"))
		with self.assertRaises(BillingClientError) as ctx:
			client.fetch(START, END)
		self.assertEqual(len(http.calls), 3)
		self.assertNotIn(KEY, str(ctx.exception))

	def test_400_not_retried_and_key_scrubbed(self):
		client, http = self.client(Resp(400, {"error": {"message": f"bad key {KEY}"}}))
		with self.assertRaises(BillingClientError) as ctx:
			client.fetch(START, END)
		self.assertEqual(len(http.calls), 1)
		self.assertNotIn(KEY, str(ctx.exception))
		self.assertIn("HTTP 400", str(ctx.exception))

	def test_failure_on_second_page_returns_nothing(self):
		client, _ = self.client(Resp(200, fixture("openai_costs_page1.json")), Resp(403, {"error": {"message": "no"}}))
		with self.assertRaises(BillingClientError):
			client.fetch(START, END)

	def test_non_json_body(self):
		client, _ = self.client(Resp(200, None))
		with self.assertRaises(BillingClientError):
			client.fetch(START, END)


class TestAnthropic(unittest.TestCase):
	def client(self, *queue, **kw):
		http = FakeHTTP(*queue)
		return make(AnthropicCostReportClient, http, **kw), http

	def test_cents_to_dollars_pagination_and_parsing(self):
		client, http = self.client(Resp(200, fixture("anthropic_cost_page1.json")), Resp(200, fixture("anthropic_cost_page2.json")))
		result = client.fetch(START, END)
		self.assertEqual(http.calls[1]["params"]["page"], "pg_2")
		self.assertEqual(http.calls[0]["params"]["starting_at"], "2026-12-10T00:00:00Z")
		self.assertEqual(http.calls[0]["params"]["ending_at"], "2026-12-13T00:00:00Z")
		rows = [(r["date"], r["model"], r["scope"], round(r["amount"], 4)) for r in result.rows]
		self.assertEqual(
			rows,
			[
				("2026-12-10", "claude-sonnet-4-5", "wrkspc_1", 123.4567),
				("2026-12-10", None, "wrkspc_2", 1.5),
				("2026-12-11", "claude-sonnet-4-5", "wrkspc_1", 0.99),
			],
		)
		self.assertEqual(result.rows[0]["line_item"], "tokens / uncached_input_tokens / standard")
		self.assertEqual(result.skipped, 3)  # unparsable amount, EUR, bucket without start

	def test_workspace_scope_filter(self):
		page = dict(fixture("anthropic_cost_page1.json"), has_more=False)
		client, _ = self.client(Resp(200, page), scope="wrkspc_2")
		self.assertEqual([r["scope"] for r in client.fetch(START, END).rows], ["wrkspc_2"])

	def test_version_header_configurable(self):
		client, http = self.client(Resp(200, {"data": [], "has_more": False}), anthropic_version="2030-01-01")
		client.fetch(START, END)
		self.assertEqual(http.calls[0]["headers"]["anthropic-version"], "2030-01-01")
		client, http = self.client(Resp(200, {"data": [], "has_more": False}), anthropic_version=" ")
		client.fetch(START, END)
		self.assertEqual(http.calls[0]["headers"]["anthropic-version"], acr.DEFAULT_ANTHROPIC_VERSION)

	def test_auth_style(self):
		client, http = self.client(Resp(200, {"data": []}), auth_style="x-api-key")
		client.fetch(START, END)
		self.assertEqual(http.calls[0]["headers"]["x-api-key"], KEY)
		self.assertNotIn("Authorization", http.calls[0]["headers"])
		client, http = self.client(Resp(200, {"data": []}))
		client.fetch(START, END)
		self.assertEqual(http.calls[0]["headers"]["Authorization"], f"Bearer {KEY}")

	def test_retry_500_then_ok(self):
		client, http = self.client(Resp(503), Resp(200, {"data": [], "has_more": False}))
		client.fetch(START, END)
		self.assertEqual((len(http.calls), client.sleeps), (2, [1]))

	def test_exhausted_retries_error(self):
		client, http = self.client(Resp(500), Resp(500), Resp(500))
		with self.assertRaises(BillingClientError) as ctx:
			client.fetch(START, END)
		self.assertIn("HTTP 500", str(ctx.exception))
		self.assertEqual(len(http.calls), 3)


class TestFactory(unittest.TestCase):
	def test_get_client(self):
		self.assertIsInstance(get_client("OpenAI Costs", KEY), OpenAICostsClient)
		self.assertIsInstance(get_client("Anthropic Cost Report", KEY, anthropic_version="x"), AnthropicCostReportClient)
		with self.assertRaises(BillingClientError):
			get_client("Nope", KEY)
		with self.assertRaises(BillingClientError):
			get_client("OpenAI Costs", "")


if __name__ == "__main__":
	unittest.main()
