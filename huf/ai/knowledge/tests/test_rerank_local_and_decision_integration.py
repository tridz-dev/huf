"""Live-bench checks for the BGE and Decision rerankers (needs a site with the Huf app)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge.rerank import bge_local
from huf.ai.knowledge.rerank.base import RerankBudget, RerankConfig
from huf.ai.knowledge.rerank.decision_reranker import DecisionReranker
from huf.ai.knowledge.rerank.registry import get_reranker, get_reranker_registry


class TestRerankLocalAndDecisionIntegration(IntegrationTestCase):
	def test_registry_resolves_both_builtin_rerankers(self):
		registry = get_reranker_registry()
		self.assertIn("bge_local", registry)
		self.assertIn("decision", registry)
		self.assertIsInstance(get_reranker("decision"), DecisionReranker)

	def test_missing_decision_policy_declines_without_raising(self):
		reranker = DecisionReranker()
		reranker.configure(
			RerankConfig(
				enabled=True, model="No Such Policy", provider_options={"backend": "fake", "mode": "Enforce"}
			)
		)
		with patch.object(bge_local, "load_cross_encoder"):
			result = reranker.rerank("q", ["a", "b"], 2, RerankBudget())
		self.assertIn(result.skipped_reason, ("decision_runtime_unavailable", "decision_error"))
		self.assertEqual(result.scored, [])

	def test_bge_declines_cleanly_without_sentence_transformers(self):
		self.assertFalse(frappe.db.exists("Decision Policy", "No Such Policy"))
		reranker = get_reranker("bge_local")
		reranker.configure(RerankConfig(enabled=True, model="BAAI/bge-reranker-base"))
		with patch.object(
			bge_local, "load_cross_encoder", side_effect=bge_local.RerankerDependencyMissing("x")
		):
			result = reranker.rerank("q", ["a"], 1, RerankBudget())
		self.assertEqual(result.skipped_reason, "dependency_missing")
