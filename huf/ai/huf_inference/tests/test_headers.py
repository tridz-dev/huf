"""HUF Inference attribution headers: built from run context, brand-gated."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from huf.ai.huf_inference.headers import build_attribution_headers, resolve_run_context
from huf.ai.providers.litellm import _apply_provider_headers

BRAND = "huf-inference"


class _Provider(dict):
	pass


class TestBuildHeaders(unittest.TestCase):
	def test_full_context(self):
		ctx = {"run": "R2", "root_run": "R1", "parent_run": "R1", "agent": "Sales Bot", "feature": "workflow"}
		self.assertEqual(
			build_attribution_headers(BRAND, ctx, version="1.0.0"),
			{
				"X-Huf-Run-Id": "R2",
				"X-Huf-Root-Run-Id": "R1",
				"X-Huf-Parent-Run-Id": "R1",
				"X-Huf-Agent": "Sales Bot",
				"X-Huf-Feature": "workflow",
				"X-Huf-Installation-Version": "1.0.0",
			},
		)

	def test_not_added_for_other_brands(self):
		ctx = {"run": "R1", "agent": "A"}
		self.assertEqual(build_attribution_headers("openai", ctx, version="1"), {})
		self.assertEqual(build_attribution_headers(None, ctx, version="1"), {})

	def test_empty_values_omitted_and_truncated(self):
		out = build_attribution_headers(BRAND, {"run": "R1", "agent": "x" * 300, "feature": ""})
		self.assertEqual(len(out["X-Huf-Agent"]), 128)
		self.assertNotIn("X-Huf-Feature", out)
		self.assertNotIn("X-Huf-Parent-Run-Id", out)


class TestResolveRunContext(unittest.TestCase):
	def _chain(self, parents):
		return lambda doctype, name, field: parents.get(name)

	def test_top_level_run_is_its_own_root(self):
		with patch("huf.ai.huf_inference.headers.frappe.db.get_value", self._chain({"R1": None})):
			ctx = resolve_run_context({"agent_run_id": "R1"}, agent="A")
		self.assertEqual((ctx["run"], ctx["root_run"], ctx["parent_run"]), ("R1", "R1", None))

	def test_subagent_run_carries_root_run_id(self):
		parents = {"R3": "R2", "R2": "R1", "R1": None}
		with patch("huf.ai.huf_inference.headers.frappe.db.get_value", self._chain(parents)):
			ctx = resolve_run_context({"agent_run_id": "R3", "feature": "chat"}, agent="Sub")
		self.assertEqual((ctx["run"], ctx["root_run"], ctx["parent_run"]), ("R3", "R1", "R2"))
		self.assertEqual(ctx["feature"], "chat")

	def test_parent_cycle_terminates(self):
		parents = {"A": "B", "B": "A"}
		with patch("huf.ai.huf_inference.headers.frappe.db.get_value", self._chain(parents)):
			ctx = resolve_run_context({"agent_run_id": "A"})
		self.assertIn(ctx["root_run"], ("A", "B"))

	def test_no_context(self):
		self.assertEqual(resolve_run_context(None), {})


class TestLitellmInjection(unittest.TestCase):
	def _apply(self, brand, context, extra=None):
		kwargs = {}
		provider = _Provider(provider_brand=brand, extra_headers=extra or "")
		with patch("huf.ai.huf_inference.headers.frappe.db.get_value", lambda *a, **k: None):
			_apply_provider_headers(kwargs, provider, context, agent="Bot")
		return kwargs.get("extra_headers", {})

	def test_added_for_huf_inference(self):
		h = self._apply(BRAND, {"agent_run_id": "R1", "feature": "chat"})
		self.assertEqual(h["X-Huf-Run-Id"], "R1")
		self.assertEqual(h["X-Huf-Root-Run-Id"], "R1")
		self.assertEqual(h["X-Huf-Agent"], "Bot")

	def test_not_added_for_other_brand(self):
		self.assertEqual(self._apply("openai", {"agent_run_id": "R1"}), {})

	def test_provider_extra_headers_still_applied(self):
		h = self._apply("openai", {"agent_run_id": "R1"}, extra='{"X-Foo": "bar"}')
		self.assertEqual(h, {"X-Foo": "bar"})
