"""D8: a failed search is reported as a failure (not 'nothing matched') and repeated failures flag the source."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import retriever
from huf.ai.knowledge.library import search_health
from huf.ai.knowledge.insights import playground
from huf.huf.doctype.knowledge_source import knowledge_source as ks


class _FakeCache:
	def __init__(self):
		self.store = {}

	def get_value(self, key):
		return self.store.get(key)

	def set_value(self, key, val, expires_in_sec=None):
		self.store[key] = val

	def delete_value(self, key):
		self.store.pop(key, None)


class _Down:
	def initialize(self, *_a):
		pass

	def search(self, *_a, **_k):
		raise ConnectionError("Connection refused to 10.0.0.1:8080")


class _Up(_Down):
	def search(self, *_a, **_k):
		return []


def _source(status="Ready"):
	return frappe._dict(name="S1", status=status, disabled=0, knowledge_type="weaviate", total_chunks=3)


class TestReasons(unittest.TestCase):
	def test_connection_errors_are_unreachable(self):
		for exc in (ConnectionError("x"), TimeoutError(), RuntimeError("Could not connect to Weaviate"), OSError("no")):
			self.assertEqual(search_health.reason_for(exc), search_health.UNREACHABLE)

	def test_other_errors_are_plain_failures_without_raw_text(self):
		reason = search_health.reason_for(ValueError("secret key sk-123 bad"))
		self.assertEqual(reason, search_health.FAILED)
		self.assertNotIn("sk-123", reason)


class _SearchCase(unittest.TestCase):
	def setUp(self):
		self.cache = _FakeCache()
		self.db = MagicMock()
		self.db.get_value.return_value = "Ready"
		self.backend = _Down
		for p in (
			patch.object(search_health.frappe, "cache", self.cache, create=True),
			patch.object(search_health.frappe, "db", self.db),
			patch.object(retriever.frappe, "get_doc", side_effect=lambda *_a: _source()),
			patch.object(retriever.frappe, "has_permission", return_value=True),
			patch.object(retriever.frappe, "log_error"),
			patch.object(retriever, "get_backend", side_effect=lambda _t: self.backend),
			patch.object(retriever, "_build_backend_config", return_value={}),
			patch.object(retriever, "resolve_mode", return_value=(None, None)),
		):
			p.start()
			self.addCleanup(p.stop)

	def search(self):
		return retriever.run_search("q", ["S1"])


class TestRunSearchErrors(_SearchCase):
	def test_outcome_reports_error_per_source(self):
		out = self.search()
		self.assertEqual(out["results"], [])
		self.assertEqual(out["errors"], [{"source": "S1", "reason": search_health.UNREACHABLE}])
		self.assertEqual(out["stats"]["per_source"][0]["skipped"], "error")

	def test_genuine_empty_result_has_no_errors(self):
		self.backend = _Up
		self.assertEqual(self.search()["errors"], [])

	def test_one_blip_keeps_source_ready(self):
		self.search()
		self.db.set_value.assert_not_called()

	def test_three_failures_flag_source_not_working(self):
		for _ in range(3):
			self.search()
		args = self.db.set_value.call_args.args
		self.assertEqual(args[:2], ("Knowledge Source", "S1"))
		self.assertEqual(args[2]["status"], "Error")

	def test_success_resets_the_counter(self):
		self.search()
		self.search()
		self.backend = _Up
		self.search()
		self.backend = _Down
		self.search()
		self.search()
		self.db.set_value.assert_not_called()

	def test_failures_outside_the_window_do_not_count(self):
		with patch.object(search_health.time, "time", return_value=1000.0):
			self.search()
			self.search()
		with patch.object(search_health.time, "time", return_value=1000.0 + search_health.WINDOW_SECONDS + 1):
			self.search()
		self.db.set_value.assert_not_called()

	def test_does_not_flip_a_source_that_is_not_ready(self):
		self.db.get_value.return_value = "Indexing"
		for _ in range(4):
			self.search()
		self.db.set_value.assert_not_called()


class TestPlaygroundAndTestSearch(_SearchCase):
	def _playground(self):
		with (
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "modes_for", return_value=[]),
			patch.object(playground, "get_search_diagnostics", return_value=[]),
		):
			return playground.playground_search("S1", "q")

	def test_playground_payload_has_errors_list(self):
		out = self._playground()
		self.assertEqual(out["errors"], [{"source": "S1", "reason": search_health.UNREACHABLE}])

	def test_test_search_list_mode_raises_instead_of_empty(self):
		with (
			patch.object(ks.frappe, "has_permission", return_value=True),
			patch.object(ks.frappe, "get_all", return_value=[]),
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "modes_for", return_value=[]),
			patch.object(playground, "get_search_diagnostics", return_value=[]),
		):
			with self.assertRaises(frappe.ValidationError) as cm:
				ks.test_search("S1", "q")
		self.assertIn("could not be searched", str(cm.exception))
		self.assertIn("unreachable", str(cm.exception))

	def test_test_search_empty_ok_when_no_error(self):
		self.backend = _Up
		with (
			patch.object(ks.frappe, "has_permission", return_value=True),
			patch.object(ks.frappe, "get_all", return_value=[]),
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "modes_for", return_value=[]),
			patch.object(playground, "get_search_diagnostics", return_value=[]),
		):
			self.assertEqual(ks.test_search("S1", "q"), [])
