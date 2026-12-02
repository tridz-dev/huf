"""Unit tests (no bench) for huf.ai.evals.knowledge_eval."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.evals import knowledge_eval as ke


def res(cid, text, score):
	return {"chunk_id": cid, "text": text, "title": "", "ref": None, "score": score}


class TestMetricMath(unittest.TestCase):
	def test_basic(self):
		rels = [False, True, False, True]
		self.assertEqual(ke.precision_at_k(rels, 4), 0.5)
		self.assertEqual(ke.precision_at_k(rels, 2), 0.5)
		self.assertEqual(ke.reciprocal_rank(rels), 0.5)
		self.assertEqual(ke.hit(rels, 1), 0.0)
		self.assertEqual(ke.hit(rels, 2), 1.0)
		self.assertEqual(ke.recall_at_k(rels, 2, 4), 1.0)
		self.assertEqual(ke.recall_at_k(rels, 4, 4), 0.5)

	def test_empty_and_zero(self):
		self.assertEqual(ke.precision_at_k([], 5), 0.0)
		self.assertEqual(ke.reciprocal_rank([False]), 0.0)
		self.assertEqual(ke.recall_at_k([True], 0, 5), 0.0)
		self.assertEqual(ke.ndcg_at_k([True], 0, 5), 0.0)

	def test_ndcg(self):
		self.assertAlmostEqual(ke.ndcg_at_k([True, True], 2, 2), 1.0)
		expected = (1 / math.log2(3)) / (1 + 1 / math.log2(3))
		self.assertAlmostEqual(ke.ndcg_at_k([False, True], 2, 2), expected)


class TestScoring(unittest.TestCase):
	def test_tie_break_by_chunk_id(self):
		out = ke.order_results([res("b", "x", 1), res("a", "x", 1), res("c", "x", 2)])
		self.assertEqual([r["chunk_id"] for r in out], ["c", "a", "b"])

	def test_score_ranking(self):
		results = [res("1", "Refund policy text", 0.9), res("2", "unrelated", 0.8), res("3", "Shipping info", 0.7)]
		m = ke.score_ranking(results, ["refund", "shipping", "warranty"], ["secret"], 3)
		self.assertEqual(m["missing"], ["warranty"])
		self.assertAlmostEqual(m["recall_at_k"], 2 / 3)
		self.assertAlmostEqual(m["precision_at_k"], 2 / 3)
		self.assertEqual(m["mrr"], 1.0)
		self.assertEqual(m["leaked"], [])

	def test_exclude_and_chunk_id_match(self):
		m = ke.score_ranking([res("doc-9", "has SECRET inside", 1)], ["doc-9"], ["secret"], 5)
		self.assertEqual(m["hit_rate"], 1.0)
		self.assertEqual(m["leaked"], ["secret"])

	def test_no_expectations_gives_none(self):
		m = ke.score_ranking([res("1", "x", 1)], [], [], 5)
		self.assertIsNone(m["mrr"])


class TestEvaluateCase(unittest.TestCase):
	def test_pass_and_missing(self):
		ok = ke.evaluate_case("q", {"must_include": ["refund"]}, ["S"], search=lambda *a, **k: [res("1", "refund", 1)])
		self.assertEqual(ok["status"], "Pass")
		bad = ke.evaluate_case("q", {"must_include": ["refund"]}, ["S"], search=lambda *a, **k: [])
		self.assertEqual(bad["status"], "Fail")

	def test_denied_leak_fails(self):
		exp = {"permission": {"expect": "denied"}}
		self.assertEqual(ke.evaluate_case("q", exp, ["S"], search=lambda *a, **k: [res("1", "x", 1)])["status"], "Fail")
		self.assertEqual(ke.evaluate_case("q", exp, ["S"], search=lambda *a, **k: [])["status"], "Pass")

	def test_permission_error_passes_when_denial_expected(self):
		def refuse(*a, **k):
			raise frappe.PermissionError("no read on source")

		exp = {"permission": {"expect": "denied"}}
		self.assertEqual(ke.evaluate_case("q", exp, ["S"], search=refuse)["status"], "Pass")

	def test_permission_error_still_raises_when_allowed_expected(self):
		def refuse(*a, **k):
			raise frappe.PermissionError("no read on source")

		with self.assertRaises(frappe.PermissionError):
			ke.evaluate_case("q", {"must_include": ["x"]}, ["S"], search=refuse)

	def test_search_error_is_error(self):
		def boom(*a, **k):
			raise ValueError("down")

		self.assertEqual(ke.evaluate_case("q", {}, ["S"], search=boom)["status"], "Error")

	def test_parse_expected_tolerant(self):
		self.assertEqual(ke.parse_expected("{nope")["expect"], "allowed")
		self.assertEqual(ke.parse_expected({"permission": {"expect": "weird"}})["expect"], "allowed")


class TestImpersonation(unittest.TestCase):
	def test_denied_without_rights_and_user_unchanged(self):
		with patch.object(frappe, "session", SimpleNamespace(user="plain@x.com")), patch.object(ke, "can_impersonate", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				with ke.impersonate("other@x.com"):
					pass
			self.assertEqual(frappe.session.user, "plain@x.com")

	def test_restores_user_on_exception(self):
		calls = []
		with patch.object(frappe, "session", SimpleNamespace(user="admin@x.com")), patch.object(ke, "can_impersonate", return_value=True), \
			patch.object(frappe.db, "exists", return_value=True), patch.object(frappe, "set_user", side_effect=calls.append), \
			patch.object(ke.impersonate, "_audit"):
			with self.assertRaises(RuntimeError):
				with ke.impersonate("t@x.com"):
					raise RuntimeError("x")
		self.assertEqual(calls, ["t@x.com", "admin@x.com"])

	def test_same_user_is_noop(self):
		with patch.object(frappe, "session", SimpleNamespace(user="a@x.com")):
			with ke.impersonate("a@x.com") as ctx:
				self.assertEqual(ctx.original, "a@x.com")


class TestAggregate(unittest.TestCase):
	def test_aggregate_and_baseline(self):
		rs = [
			{"status": "Pass", "latency_ms": 10, "metrics": {"mrr": 1.0, "recall_at_k": 1.0}},
			{"status": "Fail", "latency_ms": 30, "metrics": {"mrr": 0.0, "recall_at_k": 0.5}},
			{"status": "Pass", "latency_ms": 20, "metrics": {"mrr": None}},
		]
		a = ke.aggregate(rs)
		self.assertEqual(a["mrr"], 0.5)
		self.assertEqual(a["recall_at_k"], 0.75)
		self.assertIsNone(a["ndcg"])
		self.assertEqual(a["pass_rate"], 66.67)
		cmp = ke.compare_to_baseline({"mrr": 0.4, "recall_at_k": 0.75}, {"mrr": 0.9, "recall_at_k": 0.75})
		self.assertEqual(cmp["regressed_metrics"], ["mrr"])
		self.assertFalse(ke.compare_to_baseline({"mrr": 0.9}, {"mrr": 0.9})["regressed"])
