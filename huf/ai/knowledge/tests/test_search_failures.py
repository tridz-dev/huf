"""D8: a failed search is reported as a failure (not 'nothing matched') and repeated failures flag the source."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import retriever
from huf.ai.knowledge.insights import playground
from huf.ai.knowledge.library import reasons, search_health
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
		raise ConnectionError("Connection refused to 10.0.0.1:8080")  # noqa: TRY003


class _Up(_Down):
	def search(self, *_a, **_k):
		return []


def _source(status="Ready"):
	return frappe._dict(name="S1", status=status, disabled=0, knowledge_type="weaviate", total_chunks=3)


class TestReasons(unittest.TestCase):
	def test_connection_errors_are_unreachable(self):
		for exc in (ConnectionError("x"), TimeoutError(), RuntimeError("Could not connect to Weaviate"), OSError("no")):
			self.assertEqual(search_health.reason_for(exc), reasons.SEARCH_UNREACHABLE)

	def test_other_errors_are_plain_failures_without_raw_text(self):
		reason = search_health.reason_for(ValueError("secret key sk-123 bad"))
		self.assertEqual(reason, reasons.SEARCH_FAILED)
		self.assertNotIn("sk-123", reason)


class TestSharedMapper(unittest.TestCase):
	def test_plain_reasons_for_each_cause(self):
		cases = [
			(RuntimeError("HTTP 401 Unauthorized: invalid API key sk-abc"), reasons.SEARCH_AUTH),
			(RuntimeError("403 Forbidden"), reasons.SEARCH_AUTH),
			(RuntimeError("index 'x' not found (404) at /var/lib/idx"), reasons.SEARCH_NOT_FOUND),
			(RuntimeError("429 Too Many Requests"), reasons.SEARCH_BUSY),
			(RuntimeError("Vector dimension 768 does not match 1536"), reasons.DIMENSION_MISMATCH),
			(ConnectionError("refused 10.0.0.1"), reasons.SEARCH_UNREACHABLE),
			(ValueError("boom"), reasons.SEARCH_FAILED),
		]
		for exc, want in cases:
			got = reasons.search_reason(exc)
			self.assertEqual(got, want, str(exc))
			for leak in ("sk-abc", "10.0.0.1", "/var/lib", "Traceback"):
				self.assertNotIn(leak, got)

	def test_library_card_shows_the_same_reason(self):
		self.assertEqual(reasons.friendly_reason(reasons.SEARCH_AUTH, source=True), reasons.SEARCH_AUTH)


class TestAgentToolReason(unittest.TestCase):
	def test_diagnostic_carries_the_plain_reason(self):
		doc = frappe._dict(status="Ready", disabled=0, total_chunks=3)
		with (
			patch.object(retriever.frappe, "get_doc", return_value=doc),
			patch.object(retriever.frappe, "has_permission", return_value=True),
		):
			out = retriever.get_search_diagnostics(["S1"], errored={"S1": reasons.SEARCH_AUTH})
		self.assertEqual(out[0]["reason"], reasons.SEARCH_AUTH)


class _Auth(_Down):
	def search(self, *_a, **_k):
		raise RuntimeError("401 Unauthorized: invalid API key sk-secret")  # noqa: TRY003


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
		self.assertEqual(out["errors"], [{"source": "S1", "reason": reasons.SEARCH_UNREACHABLE}])
		self.assertEqual(out["stats"]["per_source"][0]["skipped"], "error")

	def test_genuine_empty_result_has_no_errors(self):
		self.backend = _Up
		self.assertEqual(self.search()["errors"], [])

	def test_one_blip_keeps_source_ready(self):
		self.search()
		self.db.set_value.assert_not_called()

	def test_rejected_key_flags_source_at_once_with_the_reason(self):
		self.backend = _Auth
		out = self.search()
		self.assertEqual(out["errors"][0]["reason"], reasons.SEARCH_AUTH)
		args = self.db.set_value.call_args.args
		self.assertEqual(args[2]["status"], "Error")
		self.assertEqual(args[2]["error_message"], reasons.SEARCH_AUTH)

	def test_working_key_clears_the_flag_on_next_success(self):
		self.backend = _Up
		flagged = frappe._dict(name="S1", status="Error", error_message=reasons.SEARCH_AUTH, disabled=0, knowledge_type="weaviate")
		with patch.object(retriever.frappe, "get_doc", return_value=flagged):
			self.search()
		args = self.db.set_value.call_args.args
		self.assertEqual(args[2], {"status": "Ready", "error_message": ""})

	def test_indexing_error_is_not_probed(self):
		self.backend = _Up
		broken = frappe._dict(name="S1", status="Error", error_message="Index build failed", disabled=0, knowledge_type="weaviate")
		with patch.object(retriever.frappe, "get_doc", return_value=broken):
			out = self.search()
		self.assertEqual(out["stats"]["per_source"][0]["skipped"], "not_ready")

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
		self.assertEqual(out["errors"], [{"source": "S1", "reason": reasons.SEARCH_UNREACHABLE}])

	def test_test_search_list_mode_raises_instead_of_empty(self):
		with (
			patch.object(ks.frappe, "has_permission", return_value=True),
			patch.object(ks.frappe, "get_all", return_value=[]),
			patch.object(ks.frappe, "throw", side_effect=lambda m, *a, **k: (_ for _ in ()).throw(frappe.ValidationError(m))),
			patch.object(playground.frappe, "has_permission", return_value=True),
			patch.object(playground, "modes_for", return_value=[]),
			patch.object(playground, "get_search_diagnostics", return_value=[]),
		):
			with self.assertRaises(frappe.ValidationError) as cm:
				ks.test_search("S1", "q")
		self.assertIn("could not be searched", str(cm.exception))
		self.assertIn(reasons.SEARCH_UNREACHABLE, str(cm.exception))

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


class TestDiagnosticsAfterFlag(unittest.TestCase):
	def test_errored_reason_wins_over_error_status(self):
		from unittest.mock import MagicMock, patch

		from huf.ai.knowledge import retriever
		from huf.ai.knowledge.library.reasons import SEARCH_AUTH

		src = MagicMock(status="Error", disabled=0)
		with patch.object(retriever.frappe, "get_doc", return_value=src):
			diag = retriever.get_search_diagnostics(["S"], errored={"S": SEARCH_AUTH})
		self.assertEqual(diag[0]["reason"], SEARCH_AUTH)

