import json
import types
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import citations
from huf.ai.knowledge.citations import MAX_PERSISTED, build_citations, reserve_citations


class TestCitations(TestCase):
	def test_build_numbers_from_one_and_truncates(self):
		out = build_citations(
			[{"text": "x" * 500, "source": "Docs", "title": "A", "ref": "r1", "score": 0.91234}]
		)
		self.assertEqual(out[0]["n"], 1)
		self.assertEqual(len(out[0]["snippet"]), 240)
		self.assertEqual(out[0]["score"], 0.912)
		self.assertEqual(out[0]["source"], "Docs")

	def test_missing_fields_get_defaults(self):
		out = build_citations([{"text": None}])
		self.assertEqual(out[0]["title"], "Untitled")
		self.assertIsNone(out[0]["ref"])

	def _reserve(self, run_id, batches, existing=None):
		store = {"v": json.dumps(existing) if existing else None}
		flags = types.SimpleNamespace(huf_current_agent_run_id=run_id)
		with (
			patch.object(citations.frappe, "flags", flags),
			patch.object(citations.frappe, "db", new_callable=MagicMock) as db,
		):
			db.get_value.side_effect = lambda *a, **k: store["v"]
			db.set_value.side_effect = lambda d, n, f, v: store.__setitem__("v", v)
			out = [reserve_citations([{"text": "t", "source": "S"}] * n) for n in batches]
		return out, json.loads(store["v"])

	def test_headings_and_persisted_numbers_continue_across_searches(self):
		out, persisted = self._reserve("RUN-A", [2, 3])
		self.assertEqual([c["n"] for c in out[0]], [1, 2])
		self.assertEqual([c["n"] for c in out[1]], [3, 4, 5])
		self.assertEqual([c["n"] for c in persisted], [1, 2, 3, 4, 5])

	def test_cap_never_issues_numbers_without_a_persisted_source(self):
		out, persisted = self._reserve("RUN-B", [MAX_PERSISTED - 1, 5, 3])
		self.assertEqual(len(out[1]), 1)
		self.assertEqual(out[1][0]["n"], MAX_PERSISTED)
		self.assertEqual(out[2], [])
		self.assertEqual([c["n"] for c in persisted], list(range(1, MAX_PERSISTED + 1)))

	def test_concurrent_calls_get_disjoint_numbers(self):
		flags = types.SimpleNamespace(huf_current_agent_run_id="RUN-C")
		store = {"v": None}
		with (
			patch.object(citations.frappe, "flags", flags),
			patch.object(citations.frappe, "db", new_callable=MagicMock) as db,
		):
			db.get_value.side_effect = lambda *a, **k: store["v"]
			db.set_value.side_effect = lambda d, n, f, v: store.__setitem__("v", v)
			with ThreadPoolExecutor(8) as pool:
				outs = list(pool.map(lambda _: reserve_citations([{"text": "t"}] * 3), range(8)))
		numbers = sorted(c["n"] for o in outs for c in o)
		self.assertEqual(numbers, list(range(1, 25)))

	def test_no_active_run_numbers_from_one(self):
		flags = types.SimpleNamespace(huf_current_agent_run_id=None)
		with patch.object(citations.frappe, "flags", flags):
			self.assertEqual([c["n"] for c in reserve_citations([{"text": "a"}, {"text": "b"}])], [1, 2])


class TestStreamSetsRunFlag(TestCase):
	"""run_agent_stream must publish the active run id (citations persist via this flag) and clear it."""

	def test_stream_sets_and_clears_run_flag(self):
		import inspect

		from huf.ai.agent import integration

		src = inspect.getsource(integration._run_agent_stream_impl)
		self.assertIn("frappe.flags.huf_current_agent_run_id = run_doc.name", src)
		self.assertIn("frappe.flags.huf_current_agent_run_id = None", src)
