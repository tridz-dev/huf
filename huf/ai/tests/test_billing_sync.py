# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Billing sync: flag gate, idempotent upsert, revisions, isolation, failure keeps rows, no key leaks."""

import os
import sys
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.billing import sync  # noqa: E402
from huf.ai.billing.clients.base import BillingClientError, FetchResult  # noqa: E402

KEY = "sk-admin-SECRET-123"


class FakeDoc:
	def __init__(self, store, doctype):
		self.store, self.doctype, self.values = store, doctype, {}

	def update(self, values):
		self.values.update(values)

	def insert(self, **kw):
		self.store.rows.setdefault(self.doctype, {})[self.values["name"]] = dict(self.values)


class FakeStore:
	"""In-memory stand-in for the parts of frappe the sync touches."""

	def __init__(self):
		self.rows = {}
		self.accounts = {}
		self.touched = set()
		self.flag = 1
		self.models = [{"name": "claude-sonnet-4-5", "model_name": "claude-sonnet-4-5"}]
		self.frappe = MagicMock(name="frappe")
		f = self.frappe
		f.utils.now.return_value = "2026-12-12 10:00:00"
		f.db.get_single_value.side_effect = lambda dt, field: self.flag
		f.new_doc.side_effect = lambda dt: self._track(dt) or FakeDoc(self, dt)
		f.get_all.side_effect = self._get_all
		f.db.set_value.side_effect = self._set_value
		f.get_doc.side_effect = self._get_doc

	def _track(self, doctype):
		self.touched.add(doctype)

	def _get_all(self, doctype, filters=None, fields=None, pluck=None, limit_page_length=None, **kw):
		self.touched.add(doctype)
		if doctype == "AI Billing Account":
			return [n for n, a in self.accounts.items() if a.get("enabled")]
		if doctype == "AI Model":
			return self.models
		if doctype == "AI Billed Cost":
			return [dict(r) for r in self.rows.get(doctype, {}).values() if r["billing_account"] == filters["billing_account"]]
		return []

	def _set_value(self, doctype, name, values, *a, **kw):
		self.touched.add(doctype)
		if doctype == "AI Billed Cost":
			self.rows[doctype][name].update(values)
		else:
			self.accounts[name].update(values)

	def _get_doc(self, doctype, name):
		acct = MagicMock()
		acct.name = name
		acct.provider = "Anthropic"
		acct.lookback_days = 3
		return acct

	def billed(self):
		return self.rows.get("AI Billed Cost", {})


def result(*rows, skipped=0):
	return FetchResult(rows=list(rows), skipped=skipped)


def row(day="2026-12-10", model="claude-sonnet-4-5", amount=1.0, scope="w1", line_item="tokens"):
	return {"date": day, "model": model, "scope": scope, "line_item": line_item, "amount": amount,
		"currency": "USD", "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "requests": 0}


class StubClient:
	def __init__(self, *outcomes):
		self.outcomes = list(outcomes)
		self.calls = 0

	def fetch(self, start, end):
		self.calls += 1
		out = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
		if isinstance(out, Exception):
			raise out
		return out


class Base(unittest.TestCase):
	def setUp(self):
		self.store = FakeStore()
		self.store.accounts = {"acme": {"enabled": 1}, "beta": {"enabled": 1}}
		p = patch.object(sync, "frappe", self.store.frappe)
		p.start()
		self.addCleanup(p.stop)


class TestFlagGate(Base):
	def test_flag_off_makes_no_request_and_reads_no_accounts(self):
		self.store.flag = 0
		with patch.object(sync, "_client_for", side_effect=AssertionError("network!")) as client_for:
			out = sync.sync_all_accounts()
		self.assertEqual(out, {"skipped": "disabled"})
		client_for.assert_not_called()
		self.assertNotIn("AI Billing Account", self.store.touched)

	def test_billing_api_functions_refuse_when_flag_off(self):
		from huf.ai.billing import api

		self.store.flag = 0
		self.store.frappe.throw.side_effect = RuntimeError("off")
		with patch.object(api, "frappe", self.store.frappe), patch.object(api.sync, "frappe", self.store.frappe):
			with self.assertRaises(RuntimeError):
				api.sync_billing_now()
			with self.assertRaises(RuntimeError):
				api.test_billing_account("acme")


class TestUpsert(Base):
	def test_idempotent_and_revision_updates(self):
		client = StubClient(result(row(amount=1.0), row(day="2026-12-11", amount=2.0)))
		first = sync.sync_account("acme", client=client)
		self.assertEqual((first["inserted"], first["updated"]), (2, 0))
		self.assertEqual(len(self.store.billed()), 2)
		second = sync.sync_account("acme", client=client)
		self.assertEqual((second["inserted"], second["updated"], second["unchanged"]), (0, 0, 2))
		self.assertEqual(len(self.store.billed()), 2)
		revised = StubClient(result(row(amount=1.25), row(day="2026-12-11", amount=2.0)))
		third = sync.sync_account("acme", client=revised)
		self.assertEqual((third["inserted"], third["updated"], third["unchanged"]), (0, 1, 1))
		self.assertEqual(len(self.store.billed()), 2)
		amounts = sorted(r["amount"] for r in self.store.billed().values())
		self.assertEqual(amounts, [1.25, 2.0])

	def test_duplicate_keys_in_one_fetch_are_summed(self):
		client = StubClient(result(row(amount=1.0), row(amount=0.5)))
		out = sync.sync_account("acme", client=client)
		self.assertEqual(out["inserted"], 1)
		self.assertEqual(list(self.store.billed().values())[0]["amount"], 1.5)

	def test_model_mapping_to_ai_model(self):
		client = StubClient(result(row(model="claude-sonnet-4-5"), row(model="claude-sonnet-4-5-20251001", line_item="b"), row(model="mystery", line_item="c")))
		sync.sync_account("acme", client=client)
		mapped = {r["model"]: r["ai_model"] for r in self.store.billed().values()}
		self.assertEqual(mapped, {"claude-sonnet-4-5": "claude-sonnet-4-5", "claude-sonnet-4-5-20251001": "claude-sonnet-4-5", "mystery": None})

	def test_name_is_deterministic(self):
		a = sync.billed_row_name("acme", "2026-12-10", "m", "s", "l")
		self.assertEqual(a, sync.billed_row_name("acme", "2026-12-10", "m", "s", "l"))
		self.assertNotEqual(a, sync.billed_row_name("other", "2026-12-10", "m", "s", "l"))

	def test_window_covers_lookback_through_today(self):
		start, end = sync.window(3, today=date(2026, 12, 12))
		self.assertEqual((start, end), (date(2026, 12, 9), date(2026, 12, 13)))


class TestFailures(Base):
	def test_failed_fetch_keeps_existing_rows_and_records_status(self):
		sync.sync_account("acme", client=StubClient(result(row(amount=1.0))))
		before = {k: dict(v) for k, v in self.store.billed().items()}
		out = sync.sync_account("acme", client=StubClient(BillingClientError("Anthropic cost report: HTTP 500")))
		self.assertFalse(out["ok"])
		self.assertEqual(self.store.billed(), before)
		self.assertEqual(self.store.accounts["acme"]["last_sync_status"], "Failed")
		self.assertIn("HTTP 500", self.store.accounts["acme"]["last_sync_error"])

	def test_one_account_failing_does_not_stop_others(self):
		clients = {"acme": StubClient(BillingClientError("boom")), "beta": StubClient(result(row()))}
		with patch.object(sync, "_client_for", side_effect=lambda account: clients[account.name]):
			out = sync.sync_all_accounts()
		by_name = {r["account"]: r for r in out["accounts"]}
		self.assertFalse(by_name["acme"]["ok"])
		self.assertTrue(by_name["beta"]["ok"])
		self.assertEqual(len(self.store.billed()), 1)

	def test_key_never_in_status_or_output(self):
		client = StubClient(BillingClientError("Anthropic cost report: HTTP 401"))
		out = sync.sync_account("acme", client=client)
		blob = repr(out) + repr(self.store.accounts) + repr(self.store.frappe.logger.mock_calls)
		self.assertNotIn(KEY, blob)

	def test_agent_run_never_touched(self):
		sync.sync_account("acme", client=StubClient(result(row())))
		sync.sync_account("acme", client=StubClient(result(row(amount=9.0))))
		self.assertNotIn("Agent Run", self.store.touched)

	def test_test_account_saves_nothing(self):
		out = sync.test_account("acme", client=StubClient(result(row(), row(line_item="x"), skipped=2)))
		self.assertEqual(out, {"ok": True, "rows": 2, "skipped": 2})
		self.assertEqual(self.store.billed(), {})
		bad = sync.test_account("acme", client=StubClient(BillingClientError("HTTP 403")))
		self.assertEqual(bad["ok"], False)


class TestClientFor(Base):
	def test_key_read_via_get_password_and_options_passed(self):
		account = MagicMock()
		account.get_password.return_value = KEY
		account.billing_api = "Anthropic Cost Report"
		account.org_scope = "wrk_1"
		account.get.return_value = "2031-01-01"
		self.store.frappe.conf.get.return_value = None
		client = sync._client_for(account)
		account.get_password.assert_called_once_with("admin_api_key", raise_exception=False)
		self.assertEqual(client.anthropic_version, "2031-01-01")
		self.assertEqual(client.scope, "wrk_1")


if __name__ == "__main__":
	unittest.main()
