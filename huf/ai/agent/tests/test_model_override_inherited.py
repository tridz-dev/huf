"""B-02: an inherited/default conversation model is not a user model override.

Pure mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_model_override_inherited
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.agent import chat, integration


def _agent(model="M-DEFAULT", provider="P1"):
	return SimpleNamespace(name="Agent A", model=model, provider=provider)


def _rows(*pairs):
	return [SimpleNamespace(provider=p, model=m) for p, m in pairs]


class TestModelOverrideRequested(unittest.TestCase):
	def test_nothing_requested(self):
		self.assertFalse(integration.model_override_requested(_agent(), None, None))

	def test_agents_own_model_without_provider_is_not_an_override(self):
		self.assertFalse(integration.model_override_requested(_agent(), None, "M-DEFAULT"))

	def test_agents_own_pair_is_not_an_override(self):
		self.assertFalse(integration.model_override_requested(_agent(), "P1", "M-DEFAULT"))

	def test_different_model_is_an_override(self):
		self.assertTrue(integration.model_override_requested(_agent(), None, "M-OTHER"))

	def test_different_provider_is_an_override(self):
		self.assertTrue(integration.model_override_requested(_agent(), "P2", "M-DEFAULT"))


class TestIsModelOverrideAllowed(unittest.TestCase):
	def _allowed(self, model, provider=None, rows=(), capability=False):
		with patch.object(integration.frappe, "get_all", return_value=_rows(*rows)), \
			patch.object(integration.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch("huf.ai.agent.chat_guards.model_override.has_capability", return_value=capability):
			return integration.is_model_override_allowed(_agent(), provider, model, user="u@example.com")

	def test_default_model_always_allowed_without_capability(self):
		self.assertTrue(self._allowed("M-DEFAULT"))

	def test_other_model_denied_without_capability_or_allowlist(self):
		self.assertFalse(self._allowed("M-OTHER"))

	def test_other_model_allowed_with_capability(self):
		self.assertTrue(self._allowed("M-OTHER", capability=True))

	def test_allowlisted_model_allowed_with_or_without_provider(self):
		self.assertTrue(self._allowed("M-OTHER", rows=[("P1", "M-OTHER")]))
		self.assertTrue(self._allowed("M-OTHER", provider="P1", rows=[("P1", "M-OTHER")]))
		self.assertFalse(self._allowed("M-OTHER", provider="P2", rows=[("P1", "M-OTHER")]))


class TestStoredConversationModel(unittest.TestCase):
	def _stored(self, stored, allowed):
		conv = SimpleNamespace(model=stored)
		with patch.object(chat.frappe, "get_cached_doc", return_value=_agent()), \
			patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat, "is_model_override_allowed", MagicMock(return_value=allowed)) as check:
			return chat._stored_conversation_model(conv, "Agent A"), check

	def test_empty_stored_model_means_agent_default(self):
		self.assertIsNone(self._stored(None, True)[0])

	def test_stale_inherited_model_is_dropped_for_plain_user(self):
		# The agent's model changed after the conversation started: the stored value
		# is inherited, not a choice, so it must not reach the override check as one.
		self.assertIsNone(self._stored("M-OLD-DEFAULT", False)[0])

	def test_permitted_override_is_kept(self):
		self.assertEqual(self._stored("M-OTHER", True)[0], "M-OTHER")
