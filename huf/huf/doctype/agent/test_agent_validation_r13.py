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

	def test_voice_config_non_object_rejected(self):
		for raw in ("[1]", '"x"', "null"):
			with self.assertRaises(frappe.ValidationError, msg=raw):
				Agent._validate_voice_config(_agent(voice_enabled=1, voice_config=raw))

	def test_voice_off_with_bad_json_is_accepted(self):
		# Documented: voice_config is only validated while voice is enabled.
		Agent._validate_voice_config(_agent(voice_enabled=0, voice_config="[1]"))
		Agent._validate_voice_config(_agent(voice_enabled=0, voice_config="{bad"))

	@patch("huf.ai.agent.integration.time.sleep")
	@patch("huf.ai.agent.integration.frappe.db.commit")
	@patch("huf.ai.agent.integration.frappe.db.rollback")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_title_retry_redoes_lock_check_set_commit(self, get_value, set_value, rollback, commit, sleep):
		set_value.side_effect = [frappe.QueryDeadlockError(), None]
		get_value.return_value = "Chat with X"
		self.assertTrue(integration._set_conversation_title_with_retry("C1", "T", "Chat with X"))
		self.assertEqual(get_value.call_count, 2)
		for c in get_value.call_args_list:
			self.assertTrue(c.kwargs.get("for_update"))
		self.assertEqual(set_value.call_count, 2)
		rollback.assert_called_once()
		commit.assert_called_once()
		sleep.assert_called_once()

	@patch("huf.ai.agent.integration.time.sleep")
	@patch("huf.ai.agent.integration.frappe.db.commit")
	@patch("huf.ai.agent.integration.frappe.db.rollback")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_title_retry_deadlock_on_locking_read(self, get_value, set_value, rollback, commit, sleep):
		get_value.side_effect = [frappe.QueryDeadlockError(), "Chat with X"]
		self.assertTrue(integration._set_conversation_title_with_retry("C1", "T", "Chat with X"))
		rollback.assert_called_once()
		set_value.assert_called_once()

	@patch("huf.ai.agent.integration.time.sleep")
	@patch("huf.ai.agent.integration.frappe.db.commit")
	@patch("huf.ai.agent.integration.frappe.db.rollback")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_rename_during_deadlock_window_not_overwritten(self, get_value, set_value, rollback, commit, sleep):
		set_value.side_effect = frappe.QueryDeadlockError()
		get_value.side_effect = ["Chat with X", "User renamed"]
		self.assertFalse(integration._set_conversation_title_with_retry("C1", "T", "Chat with X"))
		self.assertEqual(set_value.call_count, 1)
		commit.assert_not_called()

	@patch("huf.ai.agent.integration.time.sleep")
	@patch("huf.ai.agent.integration.frappe.db.commit")
	@patch("huf.ai.agent.integration.frappe.db.rollback")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_title_retry_raises_when_exhausted(self, get_value, set_value, rollback, commit, sleep):
		get_value.return_value = "Chat with X"
		set_value.side_effect = frappe.QueryDeadlockError()
		with self.assertRaises(frappe.QueryDeadlockError):
			integration._set_conversation_title_with_retry("C1", "T", "Chat with X")
		self.assertEqual(rollback.call_count, 2)
		commit.assert_not_called()
