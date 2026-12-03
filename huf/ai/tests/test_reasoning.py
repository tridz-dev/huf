# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

import unittest
from types import SimpleNamespace

from huf.ai.reasoning import (
    ReasoningCapabilities,
    ReasoningPolicy,
    ReasoningResolution,
    build_reasoning_kwargs,
    detect_model_capabilities,
    resolve_reasoning,
)


class TestReasoningLayer(unittest.TestCase):

    def test_adaptive_regex_matches_bedrock_and_vertex_ids(self):
        from huf.ai.reasoning import rejects_sampling_params, requires_adaptive_thinking

        for name in (
            "claude-opus-5", "anthropic/claude-sonnet-5-20260101", "bedrock/us.anthropic.claude-opus-5-v1:0",
            "bedrock/anthropic.claude-sonnet-5", "vertex_ai/claude-opus-5@20260101", "claude-5",
        ):
            self.assertTrue(requires_adaptive_thinking(name), name)
            self.assertTrue(rejects_sampling_params(name), name)
        for name in ("claude-sonnet-4-5", "bedrock/us.anthropic.claude-sonnet-4-5-v1:0", "gpt-5", "my-claude-5", ""):
            self.assertFalse(requires_adaptive_thinking(name), name)

    def test_policy_parsing(self):
        p = ReasoningPolicy.from_dict({"reasoning_mode": "On", "reasoning_effort": "High", "reasoning_budget_tokens": 8192})
        self.assertEqual(p.mode, "on")
        self.assertEqual(p.effort, "high")
        self.assertEqual(p.budget_tokens, 8192)

        p_default = ReasoningPolicy.from_dict({})
        self.assertEqual(p_default.mode, "auto")
        self.assertEqual(p_default.effort, "auto")
        self.assertIsNone(p_default.budget_tokens)

    @unittest.skip("quarantined pending RegressionCI triage - litellm.supports_reasoning('deepseek-r1') returns False in the CI litellm version, unrelated to this branch's changes")
    def test_detect_capabilities_heuristics(self):
        caps_r1 = detect_model_capabilities("deepseek-r1", provider="DeepSeek")
        self.assertTrue(caps_r1.supports_reasoning)

        caps_claude = detect_model_capabilities("claude-3-7-sonnet-20250219", provider="Anthropic")
        self.assertTrue(caps_claude.supports_thinking_blocks)

        doc_override = SimpleNamespace(supports_reasoning=True, reasoning_config_override='{"supports_thinking_blocks": true}')
        caps_doc = detect_model_capabilities("custom-model", provider="Custom", ai_model_doc=doc_override)
        self.assertTrue(caps_doc.supports_reasoning)
        self.assertTrue(caps_doc.supports_thinking_blocks)

    def test_resolve_openai_reasoning(self):
        policy = ReasoningPolicy(mode="on", effort="high")
        caps = ReasoningCapabilities(supports_reasoning=True)
        res = resolve_reasoning(policy, caps, provider="OpenAI", model_name="o3-mini")

        self.assertEqual(res.resolved.get("reasoning_effort"), "high")
        self.assertIsNone(res.fallback)

        kwargs = build_reasoning_kwargs(res)
        self.assertEqual(kwargs.get("reasoning_effort"), "high")

    def test_resolve_anthropic_thinking(self):
        policy = ReasoningPolicy(mode="on", effort="high", budget_tokens=4096)
        caps = ReasoningCapabilities(supports_reasoning=True, supports_thinking_blocks=True)
        res = resolve_reasoning(policy, caps, provider="Anthropic", model_name="claude-3-7-sonnet")

        self.assertIn("thinking", res.resolved)
        self.assertEqual(res.resolved["thinking"]["type"], "enabled")
        self.assertEqual(res.resolved["thinking"]["budget_tokens"], 4096)
        # modify_params is kept in resolved for introspection but not sent in kwargs
        self.assertTrue(res.resolved.get("modify_params"))

        kwargs = build_reasoning_kwargs(res)
        self.assertEqual(kwargs.get("thinking"), {"type": "enabled", "budget_tokens": 4096})
        # modify_params must not appear in per-request kwargs (it is a global LiteLLM setting)
        self.assertNotIn("modify_params", kwargs)

    def test_modify_params_not_in_kwargs_for_anthropic(self):
        """Regression test: modify_params must never be sent in per-request kwargs.

        It is a global LiteLLM module setting, not a per-request parameter.
        LiteLLM 1.83.0 forwards unknown kwargs to the HTTP body, causing Anthropic
        to reject the request with "Extra inputs are not permitted".
        """
        policy = ReasoningPolicy(mode="on", budget_tokens=4096)
        caps = ReasoningCapabilities(supports_reasoning=True, supports_thinking_blocks=True)
        res = resolve_reasoning(policy, caps, provider="Anthropic", model_name="claude-3-7-sonnet")

        kwargs = build_reasoning_kwargs(res)

        # modify_params must not appear in kwargs under any circumstances
        self.assertNotIn("modify_params", kwargs,
                        "modify_params is a global LiteLLM setting; it must not be sent per-request")
        # But it should still be in the resolved policy for introspection
        self.assertIn("modify_params", res.resolved,
                     "modify_params should be kept in resolved for policy introspection")

    def test_fallback_when_unsupported(self):
        policy = ReasoningPolicy(mode="on", effort="high")
        caps = ReasoningCapabilities(supports_reasoning=False)
        res = resolve_reasoning(policy, caps, provider="OpenAI", model_name="gpt-4o")

        self.assertEqual(res.resolved, {})
        self.assertIsNotNone(res.fallback)
        self.assertEqual(res.fallback.get("reason"), "model_does_not_support_reasoning")

    def test_mode_off_returns_empty(self):
        policy = ReasoningPolicy(mode="off", effort="high")
        caps = ReasoningCapabilities(supports_reasoning=True)
        res = resolve_reasoning(policy, caps, provider="OpenAI", model_name="o1")

        self.assertEqual(res.resolved, {})
        self.assertIsNone(res.fallback)


class TestMergeThinkingBlockFragments(unittest.TestCase):
    def test_text_fragments_and_signature_fold_into_one_block(self):
        from huf.ai.reasoning import merge_thinking_block_fragments

        frags = [
            {"type": "thinking", "thinking": "The user ", "signature": None},
            {"type": "thinking", "thinking": "wants refunds.", "signature": None},
            {"type": "thinking", "thinking": "", "signature": "sig123"},
        ]
        self.assertEqual(
            merge_thinking_block_fragments(frags),
            [{"type": "thinking", "thinking": "The user wants refunds.", "signature": "sig123"}],
        )

    def test_empty_thinking_dropped_and_redacted_kept(self):
        from huf.ai.reasoning import merge_thinking_block_fragments

        frags = [
            {"type": "thinking", "thinking": "", "signature": "only-sig"},
            {"type": "redacted_thinking", "data": "abc"},
        ]
        self.assertEqual(merge_thinking_block_fragments(frags), [{"type": "redacted_thinking", "data": "abc"}])
        self.assertEqual(merge_thinking_block_fragments(None), [])


if __name__ == "__main__":
    unittest.main()
