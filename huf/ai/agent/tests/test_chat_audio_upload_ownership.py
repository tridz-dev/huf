"""B-03: upload_audio_and_transcribe_web must not write into another user's conversation.

Pure mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_chat_audio_upload_ownership
"""
import base64
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.agent import chat

B64 = base64.b64encode(b"RIFFfakeaudio").decode()


def _throw(msg, exc=frappe.ValidationError, *a, **k):
	raise exc(msg)


def _conv(owner="owner@example.com", agent="Agent A"):
	return SimpleNamespace(name="CONV-1", owner=owner, agent=agent, session_id="s1", model=None)


class TestAudioUploadOwnership(unittest.TestCase):
	def _call(self, conv, user, agent="Agent A"):
		with patch.object(chat.frappe, "session", SimpleNamespace(user=user)), \
			patch.object(chat.frappe, "get_doc", return_value=conv) as get_doc, \
			patch.object(chat.frappe, "throw", side_effect=_throw), \
			patch.object(chat, "_", side_effect=lambda m: m), \
			patch.object(chat, "assert_agent_access"), \
			patch.object(chat.audio_service, "save_audio_upload") as save:
			try:
				chat.upload_audio_and_transcribe_web("a.webm", B64, agent, conversation="CONV-1", transcribe_only=True)
			except frappe.PermissionError:
				return "denied", get_doc, save
			except Exception as exc:  # later steps need a site; reaching them means the check passed
				return "passed:" + type(exc).__name__, get_doc, save
			return "passed", get_doc, save

	def test_other_users_conversation_is_rejected(self):
		result, get_doc, save = self._call(_conv(owner="victim@example.com"), user="attacker@example.com")
		self.assertEqual(result, "denied")
		save.assert_not_called()
		# No Agent Message may be inserted for a foreign conversation.
		for call in get_doc.call_args_list:
			arg = call.args[0] if call.args else None
			self.assertFalse(isinstance(arg, dict) and arg.get("doctype") == "Agent Message")

	def test_conversation_of_other_agent_is_rejected(self):
		result, _, save = self._call(_conv(owner="me@example.com", agent="Agent B"), user="me@example.com")
		self.assertEqual(result, "denied")
		save.assert_not_called()

	def test_own_conversation_passes_the_check(self):
		result, _, _ = self._call(_conv(owner="me@example.com"), user="me@example.com")
		self.assertNotEqual(result, "denied")
