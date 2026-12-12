# Track-Item: det-edge-hunt
"""Sampling-parameter handling on the way to litellm.completion (pure; no LLM, no network).

Covers the draft override -> agent doc hop (falsy 0.0 must survive) and the per-model
kwargs shaping helpers that decide whether temperature/top_p reach the provider.
"""

import copy
import unittest

from huf.ai.providers import litellm as lp
from huf.ai.reasoning import rejects_sampling_params, requires_adaptive_thinking
from huf.ai.tests.test_agent_form_api import _fake_frappe, _load

AF = _load(_fake_frappe())


class _Doc:
	def __init__(self, **kw):
		self.instructions, self.prompt_mode = "saved", "Template"
		self.temperature, self.top_p = 0.7, 1.0
		self.provider, self.model = "P", "M"
		self.__dict__.update(kw)

	def get(self, key):
		return getattr(self, key, None)


class TestDraftToDoc(unittest.TestCase):
	def test_zero_values_override_saved_values(self):
		d = AF.apply_draft_overrides(_Doc(), {"temperature": 0.0, "top_p": 0.0})
		self.assertEqual((d.temperature, d.top_p), (0.0, 0.0))

	def test_top_p_only_override_leaves_temperature(self):
		d = AF.apply_draft_overrides(_Doc(), {"top_p": 0.3})
		self.assertEqual((d.temperature, d.top_p), (0.7, 0.3))

	def test_blank_and_none_keep_saved(self):
		d = AF.apply_draft_overrides(_Doc(), {"temperature": None, "top_p": "", "model": "", "instructions": None})
		self.assertEqual((d.temperature, d.top_p, d.model, d.instructions), (0.7, 1.0, "M", "saved"))
		self.assertEqual(d.prompt_mode, "Template")

	def test_instructions_switch_prompt_mode_only_when_non_empty(self):
		self.assertEqual(AF.apply_draft_overrides(_Doc(), {"instructions": "new"}).prompt_mode, "Local")
		self.assertEqual(AF.apply_draft_overrides(_Doc(), {"instructions": ""}).prompt_mode, "Template")

	def test_unknown_keys_cannot_reach_the_doc(self):
		d = AF.apply_draft_overrides(_Doc(), {"disabled": 1, "max_budget": 9, "__class__": "x"})
		self.assertFalse(hasattr(d, "disabled"))
		self.assertFalse(hasattr(d, "max_budget"))

	def test_empty_overrides_return_doc_untouched(self):
		doc = _Doc()
		before = copy.copy(doc.__dict__)
		for empty in (None, {}, ""):
			self.assertIs(AF.apply_draft_overrides(doc, empty), doc)
		self.assertEqual(doc.__dict__, before)


class TestThinkingSampling(unittest.TestCase):
	def _kw(self, thinking, **extra):
		kw = {"temperature": 0.2, "top_p": 0.4, "model": "anthropic/claude-x", **extra}
		if thinking is not None:
			kw["thinking"] = thinking
		lp._apply_anthropic_thinking_sampling(kw)
		return kw

	def test_enabled_and_adaptive_force_temperature_one_and_drop_top_p(self):
		for t in ({"type": "enabled", "budget_tokens": 1024}, {"type": "adaptive"}):
			kw = self._kw(t)
			self.assertEqual(kw["temperature"], 1)
			self.assertNotIn("top_p", kw)

	def test_zero_temperature_is_also_forced(self):
		self.assertEqual(self._kw({"type": "enabled"}, temperature=0.0)["temperature"], 1)

	def test_absent_temperature_is_not_invented(self):
		kw = {"top_p": 0.4, "thinking": {"type": "adaptive"}}
		lp._apply_anthropic_thinking_sampling(kw)
		self.assertNotIn("temperature", kw)
		self.assertNotIn("top_p", kw)

	def test_thinking_off_or_malformed_leaves_params(self):
		for t in (None, {"type": "disabled"}, {"type": "ENABLED"}, {}, "enabled", [], 1, {"budget": 1}):
			kw = self._kw(t)
			self.assertEqual((kw["temperature"], kw["top_p"]), (0.2, 0.4), repr(t))


class TestModelRejection(unittest.TestCase):
	def test_drop_helper(self):
		for model, drops in (("claude-opus-5", True), ("anthropic/claude-sonnet-5-1", True),
							 ("claude-sonnet-4-5", False), ("gpt-4o", False), ("", False), (None, False)):
			kw = {"temperature": 0.0, "top_p": 0.5, "top_k": 5, "max_tokens": 9}
			lp._drop_sampling_params_if_rejected(kw, model)
			if drops:
				self.assertEqual(kw, {"max_tokens": 9}, model)
			else:
				self.assertEqual(kw, {"temperature": 0.0, "top_p": 0.5, "top_k": 5, "max_tokens": 9}, model)

	def test_rejects_matches_adaptive_requirement(self):
		for m in ("claude-opus-5", "anthropic/claude-opus-5", "CLAUDE-OPUS-5", "gpt-4o", "gemini-2.5-pro", "", None):
			self.assertEqual(rejects_sampling_params(m), requires_adaptive_thinking(m), m)


class TestRejectionMessages(unittest.TestCase):
	kw = {"temperature": 0.3, "top_p": 0.5, "top_k": 4}

	def test_each_key_detected_from_provider_text(self):
		self.assertEqual(lp._sampling_keys_rejected("`temperature` is deprecated for this model", self.kw), ["temperature"])
		self.assertEqual(lp._sampling_keys_rejected("top_p is not supported for this model", self.kw), ["top_p"])
		self.assertEqual(lp._sampling_keys_rejected("TOP_K not supported", self.kw), ["top_k"])

	def test_supported_parameter_lists_are_not_rejections(self):
		self.assertEqual(
			lp._sampling_keys_rejected("Supported parameters: temperature, top_p, max_tokens.", self.kw), []
		)

	def test_key_not_sent_is_never_reported(self):
		self.assertEqual(lp._sampling_keys_rejected("top_p is not supported", {"temperature": 1}), [])

	def test_empty_and_none_messages(self):
		for m in ("", None):
			self.assertEqual(lp._sampling_keys_rejected(m, self.kw), [])


if __name__ == "__main__":
	unittest.main()
