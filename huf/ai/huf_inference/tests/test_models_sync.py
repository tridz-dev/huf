"""Model sync: upsert, disable removed, re-enable, never delete, idempotent (frappe mocked)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.huf_inference.models_sync import PROVIDER, sync_models

_FIELDS = (
	"modalities price_source use_custom_pricing context_window max_output_tokens supports_reasoning "
	"input_cost_per_1m_tokens output_cost_per_1m_tokens cached_input_cost_per_1m_tokens "
	"cached_input_write_cost_per_1m_tokens"
).split()


def _item(model_id, status="active", input_=2.5):
	return {
		"id": model_id,
		"status": status,
		"context_window": 128000,
		"max_output_tokens": 8192,
		"capabilities": ["tools", "reasoning"],
		"pricing": {"input": input_, "output": 10, "cached_input": 1.25},
	}


class FakeDb:
	"""Tiny in-memory AI Model table backing the patched frappe calls."""

	def __init__(self):
		self.rows = {}
		self.deleted = 0

	def get_all(self, doctype, filters=None, fields=None, limit_page_length=0):
		return [frappe._dict(r) for r in self.rows.values() if r["provider"] == filters["provider"]]

	def new_doc(self, doctype):
		db = self
		doc = MagicMock()
		store = {}
		doc.update.side_effect = store.update
		doc.insert.side_effect = lambda **kw: db.rows.__setitem__(store["model_name"], {"name": store["model_name"], **store})
		return doc

	def get_doc(self, doctype, name):
		db = self
		doc = MagicMock()
		doc.update.side_effect = db.rows[name].update
		return doc

	def exists(self, doctype, name):
		return name in self.rows

	def set_value(self, doctype, name, field, value):
		self.rows[name][field] = value


class TestModelsSync(unittest.TestCase):
	def setUp(self):
		self.db = FakeDb()
		self.client = MagicMock()
		patches = [
			patch.object(frappe, "get_all", self.db.get_all),
			patch.object(frappe, "new_doc", self.db.new_doc),
			patch.object(frappe, "get_doc", self.db.get_doc),
			patch.object(frappe.db, "set_value", self.db.set_value),
			patch.object(frappe.db, "exists", self.db.exists),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def _sync(self, items):
		self.client.list_models.return_value = items
		return sync_models(self.client)

	def test_creates_rows_with_custom_pricing(self):
		result = self._sync([_item("gpt-5")])
		self.assertEqual(result["created"], ["gpt-5"])
		row = self.db.rows["gpt-5"]
		self.assertEqual(row["provider"], PROVIDER)
		self.assertEqual(row["price_source"], "Custom")
		self.assertEqual(row["use_custom_pricing"], 1)
		self.assertEqual(row["input_cost_per_1m_tokens"], 2.5)
		self.assertEqual(row["output_cost_per_1m_tokens"], 10.0)
		self.assertEqual(row["cached_input_cost_per_1m_tokens"], 1.25)
		self.assertEqual(row["supports_reasoning"], 1)
		self.assertEqual(row["disabled"], 0)

	def test_idempotent(self):
		self._sync([_item("gpt-5")])
		result = self._sync([_item("gpt-5")])
		self.assertEqual(result, {"created": [], "updated": [], "disabled": [], "enabled": [], "skipped": []})

	def test_price_change_updates(self):
		self._sync([_item("gpt-5")])
		result = self._sync([_item("gpt-5", input_=3)])
		self.assertEqual(result["updated"], ["gpt-5"])
		self.assertEqual(self.db.rows["gpt-5"]["input_cost_per_1m_tokens"], 3.0)

	def test_removed_model_disabled_not_deleted_then_reenabled(self):
		self._sync([_item("gpt-5"), _item("old")])
		result = self._sync([_item("gpt-5")])
		self.assertEqual(result["disabled"], ["old"])
		self.assertEqual(self.db.rows["old"]["disabled"], 1)
		self.assertIn("old", self.db.rows)
		# second run does not re-report it
		self.assertEqual(self._sync([_item("gpt-5")])["disabled"], [])
		result = self._sync([_item("gpt-5"), _item("old")])
		self.assertEqual(result["enabled"], ["old"])
		self.assertEqual(self.db.rows["old"]["disabled"], 0)

	def test_upstream_disabled_status_counts_as_removed(self):
		self._sync([_item("a")])
		result = self._sync([_item("a", status="disabled")])
		self.assertEqual(result["disabled"], ["a"])

	def test_id_owned_by_another_provider_is_stored_with_a_prefix(self):
		self.db.rows["openai/gpt-5"] = {"name": "openai/gpt-5", "model_name": "openai/gpt-5", "provider": "OpenRouter"}
		result = self._sync([_item("openai/gpt-5"), _item("gpt-4.1-mini")])
		self.assertEqual(result["skipped"], [])
		self.assertEqual(result["created"], ["openai/gpt-5", "gpt-4.1-mini"])
		self.assertEqual(self.db.rows["openai/gpt-5"]["provider"], "OpenRouter")
		self.assertEqual(self.db.rows["huf-inference/openai/gpt-5"]["provider"], PROVIDER)
		# idempotent: the prefixed row is matched back to its gateway id, not recreated
		again = self._sync([_item("openai/gpt-5"), _item("gpt-4.1-mini")])
		self.assertEqual(again, {"created": [], "updated": [], "disabled": [], "enabled": [], "skipped": []})
		# and disabled when the gateway drops it
		self.assertEqual(self._sync([_item("gpt-4.1-mini")])["disabled"], ["openai/gpt-5"])
		self.assertEqual(self.db.rows["huf-inference/openai/gpt-5"]["disabled"], 1)

	def test_gateway_id_strips_only_the_clash_prefix(self):
		from huf.ai.huf_inference.models_sync import gateway_id

		self.assertEqual(gateway_id("huf-inference/openai/gpt-6-luna"), "openai/gpt-6-luna")
		self.assertEqual(gateway_id("openai/gpt-6-luna"), "openai/gpt-6-luna")


class TestClashPrefixRouting(unittest.TestCase):
	def test_prefix_never_reaches_the_gateway(self):
		from huf.ai.providers.litellm import _normalize_model_name

		self.assertEqual(
			_normalize_model_name("huf-inference/openai/gpt-6-luna", PROVIDER, brand="huf-inference"),
			"openai/openai/gpt-6-luna",
		)
		self.assertEqual(
			_normalize_model_name("anthropic/claude-opus-5-5", PROVIDER, brand="huf-inference"),
			"openai/anthropic/claude-opus-5-5",
		)
