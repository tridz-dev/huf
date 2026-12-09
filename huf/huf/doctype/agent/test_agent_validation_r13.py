"""Unit tests (no DB) for Agent voice_config / max_upload_size_mb validation and title deadlock retry."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from huf.ai.agent import integration
from huf.huf.doctype.agent.agent import Agent


def _agent(**kw):
	return SimpleNamespace(**kw)


class TestAgentValidationR13(TestCase):
	def test_voice_config_invalid_json_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			Agent._validate_voice_config(_agent(voice_enabled=1, voice_config="{not json"))

	def test_voice_config_valid_empty_or_disabled_ok(self):
		Agent._validate_voice_config(_agent(voice_enabled=1, voice_config='{"a": 1}'))
		Agent._validate_voice_config(_agent(voice_enabled=1, voice_config=""))
		Agent._validate_voice_config(_agent(voice_enabled=0, voice_config="{bad"))

	def test_negative_upload_size_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			Agent._validate_max_upload_size(_agent(max_upload_size_mb=-1))

	def test_upload_size_zero_positive_none_ok(self):
		for v in (0, 10, None):
			Agent._validate_max_upload_size(_agent(max_upload_size_mb=v))

	@patch("huf.ai.agent.integration.time.sleep")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	def test_title_retry_succeeds_after_deadlock(self, set_value, sleep):
		set_value.side_effect = [frappe.QueryDeadlockError(), None]
		integration._set_conversation_title_with_retry("C1", "T")
		self.assertEqual(set_value.call_count, 2)
		sleep.assert_called_once()

	@patch("huf.ai.agent.integration.time.sleep")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	def test_title_retry_raises_when_exhausted(self, set_value, sleep):
		set_value.side_effect = frappe.QueryDeadlockError()
		with self.assertRaises(frappe.QueryDeadlockError):
			integration._set_conversation_title_with_retry("C1", "T")
		self.assertEqual(set_value.call_count, 2)
