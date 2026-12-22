# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Template analytics: Meta pages summed per template, ids batched by 10 (pure Python, no frappe)."""

import json
import unittest

from huf.ai.gateway_adapters.whatsapp_template_parts import analytics as wa

PAGE = {"data": [{"granularity": "DAILY", "data_points": [
	{"template_id": "1", "start": 1, "end": 2, "sent": 5, "delivered": 4, "read": 2, "clicked": [{"type": "url_button", "button_content": "Shop", "count": 1}]},
	{"template_id": "1", "start": 2, "end": 3, "sent": 1, "delivered": 1, "read": 1, "clicked": [{"type": "url_button", "button_content": "Shop", "count": 2}]},
	{"template_id": "2", "start": 1, "end": 2, "sent": 3},
]}]}


class _Resp:
	def __init__(self, data):
		self.data = data

	def raise_for_status(self):
		return None

	def json(self):
		return self.data


class TestTemplateAnalytics(unittest.TestCase):
	def test_aggregate_sums_days_and_clicks(self):
		out = wa.aggregate([PAGE])
		self.assertEqual({k: out["1"][k] for k in ("sent", "delivered", "read", "clicked")}, {"sent": 6, "delivered": 5, "read": 3, "clicked": 3})
		self.assertEqual(out["1"]["clicks"], [{"type": "url_button", "button_content": "Shop", "count": 3}])
		self.assertEqual(out["2"]["sent"], 3)
		self.assertEqual(out["2"]["clicked"], 0)

	def test_fetch_batches_ten_ids_per_call_and_follows_paging(self):
		calls = []

		def get(url, headers=None, params=None, timeout=None):
			calls.append((url, params))
			if url.endswith("template_analytics") and len(calls) == 1:
				return _Resp({"data": [], "paging": {"next": "https://graph.example/next"}})
			return _Resp({"data": []})

		acct = {"url": "https://graph.example", "version": "v21.0", "business_id": "W1", "token": "t"}
		report = {"partial": False}
		wa.fetch(acct, [str(i) for i in range(12)], 7, get, now=1_000_000, report=report)
		self.assertFalse(report["partial"])
		self.assertEqual(len(calls), 3)  # batch 1 + its next page, batch 2
		self.assertEqual(len(json.loads(calls[0][1]["template_ids"])), 10)
		self.assertIsNone(calls[1][1])
		self.assertEqual(json.loads(calls[2][1]["template_ids"]), ["10", "11"])
		self.assertEqual(calls[0][1]["end"] - calls[0][1]["start"], 7 * 86400)

	def test_paging_next_on_another_host_is_not_followed(self):
		calls = []

		def get(url, headers=None, params=None, timeout=None):
			calls.append(url)
			return _Resp({"data": [], "paging": {"next": "https://evil.example/steal"}})

		acct = {"url": "https://graph.example", "version": "v21.0", "business_id": "W1", "token": "t"}
		report = {"partial": False}
		wa.fetch(acct, ["1"], 7, get, now=1_000_000, report=report)
		self.assertEqual(calls, ["https://graph.example/v21.0/W1/template_analytics"])
		self.assertTrue(report["partial"])

	def test_paging_loop_is_capped(self):
		calls = []

		def get(url, headers=None, params=None, timeout=None):
			calls.append(url)
			return _Resp({"data": [], "paging": {"next": "https://graph.example/next"}})

		acct = {"url": "https://graph.example", "version": "v21.0", "business_id": "W1", "token": "t"}
		report = {"partial": False}
		wa.fetch(acct, ["1"], 7, get, now=1_000_000, report=report)
		self.assertEqual(len(calls), wa.MAX_PAGES)
		self.assertTrue(report["partial"])

	def test_scheme_downgrade_is_not_followed(self):
		calls = []

		def get(url, headers=None, params=None, timeout=None):
			calls.append(url)
			return _Resp({"data": [], "paging": {"next": "http://graph.example/next"}})

		acct = {"url": "https://graph.example", "version": "v21.0", "business_id": "W1", "token": "t"}
		wa.fetch(acct, ["1"], 7, get, now=1_000_000)
		self.assertEqual(len(calls), 1)
