"""Bench tests: eval runner over the real retriever with a fake backend (no network)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import retriever
from huf.ai.knowledge.backends import ChunkResult
from huf.ai.knowledge.eval import gate, runner

SRC = "T02PR14 SRC"
CORPUS = [
	("Refunds are issued within 30 days.", "Refund policy", "KI-1"),
	("Shipping takes 3 to 5 days.", "Shipping", "KI-2"),
	("Passwords rotate every 90 days.", "Security", "KI-3"),
]


class _Backend:
	def initialize(self, source_name, config):
		self.source_name = source_name

	def search(self, query, top_k=5, filters=None):
		words = {w.lower().strip("?.") for w in query.split()}
		scored = []
		for text, title, iid in CORPUS:
			overlap = len(words & {w.lower().strip(".") for w in text.split()})
			if overlap:
				scored.append((float(overlap), text, title, iid))
		scored.sort(reverse=True)
		return [
			ChunkResult(chunk_id=f"c{i}", text=t, title=ti, score=s, metadata={"input_id": iid})
			for i, (s, t, ti, iid) in enumerate(scored[:top_k])
		]


DATASET = [
	{"query": "refunds days", "expected_inputs": ["KI-1"]},
	{"query": "shipping days", "expected_passages": ["re:Shipping takes \\d"]},
	{"query": "zzzz unknown", "expected_inputs": []},
	{"query": "refunds days", "expect_denied": True, "as_user": "Guest"},
]


class TestEvalRunner(IntegrationTestCase):
	def setUp(self):
		if frappe.db.exists("Knowledge Source", SRC):
			frappe.delete_doc("Knowledge Source", SRC, force=True)
		frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": SRC,
				"scope": "Global",
				"storage_mode": "Frappe File",
				"knowledge_type": "sqlite_fts",
				"status": "Ready",
				"chunk_size": 512,
				"chunk_overlap": 50,
			}
		).insert(ignore_permissions=True)
		self._p = patch.object(retriever, "get_backend", lambda t: _Backend)
		self._p.start()

	def tearDown(self):
		self._p.stop()
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_metrics_and_permission_denial(self):
		rep = runner.run_retrieval_eval(DATASET, SRC, {"top_k": 3})
		m = rep["metrics"]
		self.assertEqual(m["recall@3"], 1.0)
		self.assertEqual(m["mrr"], 1.0)
		self.assertEqual(m["abstain_accuracy"], 1.0)
		# Guest cannot read the source: results are empty, so the denied case passes
		self.assertEqual(m["permission_accuracy"], 1.0)
		self.assertEqual(rep["dataset_size"], 4)
		self.assertEqual(rep["scored_cases"], 2)
		self.assertEqual(frappe.session.user, "Administrator")  # restored

	def test_denied_case_fails_when_results_leak(self):
		ds = [{"query": "refunds days", "expect_denied": True}]  # runs as Administrator: sees results
		rep = runner.run_retrieval_eval(ds, SRC)
		self.assertEqual(rep["metrics"]["permission_accuracy"], 0.0)

	def test_as_user_blocked_outside_tests(self):
		old = frappe.flags.in_test
		frappe.flags.in_test = False
		try:
			with self.assertRaises(frappe.ValidationError):
				runner.run_retrieval_eval(DATASET[3:], SRC)
		finally:
			frappe.flags.in_test = old

	def test_reproducible(self):
		a = runner.run_retrieval_eval(DATASET, SRC)
		b = runner.run_retrieval_eval(DATASET, SRC)
		self.assertEqual(a["metrics"], b["metrics"])
		self.assertEqual(
			[q.get("metrics") for q in a["per_query"]], [q.get("metrics") for q in b["per_query"]]
		)

	def test_latency_uses_clock(self):
		ticks = iter(range(0, 100, 1))
		rep = runner.run_retrieval_eval(DATASET[:1], SRC, clock=lambda: next(ticks))
		self.assertEqual(rep["per_query"][0]["latency_ms"], 1000.0)

	def test_config_variants_and_regression_gate(self):
		variants = runner.compare_configs(
			DATASET[:2],
			SRC,
			{"base": {"top_k": 3}, "strict": {"top_k": 3, "min_score": 99, "threshold_mode": "raw"}},
		)
		self.assertEqual(variants["base"]["label"], "base")
		self.assertEqual(variants["strict"]["metrics"]["recall@3"], 0.0)
		res = gate.compare_reports(variants["strict"], variants["base"])
		self.assertFalse(res.passed)
		self.assertTrue(gate.compare_reports(variants["base"], variants["base"]).passed)

	def test_gate_default_metrics_follow_k(self):
		base = {"k": 3, "metrics": {"recall@3": 1.0, "mrr": 1.0}}
		bad = {"k": 3, "metrics": {"recall@3": 0.5, "mrr": 1.0}}
		self.assertFalse(gate.compare_reports(bad, base).passed)

	def test_rerank_override_forced_off_and_cost(self):
		seen = []
		real = retriever._resolve_rerank

		def spy(sources, agent):
			cfg = real(sources, agent)
			seen.append(cfg.enabled)
			return cfg

		with patch.object(retriever, "_resolve_rerank", spy):
			runner.run_retrieval_eval(DATASET[:1], SRC, {"rerank": False})
		self.assertEqual(seen, [False])

	def test_sink_and_file_entry(self):
		import json
		import os
		import tempfile

		saved = []

		class Sink:
			def save(self, report):
				saved.append(report)

		with tempfile.TemporaryDirectory() as d:
			p, out = os.path.join(d, "ds.jsonl"), os.path.join(d, "out.json")
			with open(p, "w") as fh:
				fh.write("\n".join(json.dumps(r) for r in DATASET[:2]))
			rep = runner.run_retrieval_eval_file(p, SRC, '{"top_k": 3}', output=out, sink=Sink())
			with open(out) as fh:
				self.assertEqual(json.load(fh)["metrics"], rep["metrics"])
		self.assertEqual(len(saved), 1)
