"""Regression tests for the speech gaps found in agent-settings QA round 6."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.handlers import media


class TestGeneratedAudioFilename(unittest.TestCase):
	def test_no_conversation_never_names_the_file_none(self):
		name = media._generated_audio_filename(None, "mp3")
		self.assertNotIn("None", name)
		self.assertTrue(name.startswith("generated_audio_") and name.endswith(".mp3"))
		self.assertNotEqual(name, media._generated_audio_filename(None, "mp3"))

	def test_conversation_keeps_the_message_index(self):
		self.assertEqual(media._generated_audio_filename(7, "wav"), "generated_audio_7.wav")


class TestVoiceMessageSingleUserTurn(unittest.TestCase):
	def test_agent_run_does_not_add_a_second_user_message(self):
		from huf.ai.agent import chat

		conv = MagicMock(name="conv", session_id="s1")
		conv.name = "CONV-1"
		conv.model = None
		with (
			patch.object(chat, "assert_agent_access"),
			patch.object(chat.frappe, "get_doc", return_value=MagicMock()),
			patch.object(chat, "ConversationManager") as cm,
			patch.object(chat.audio_service, "save_audio_upload", return_value={"file_id": "F", "file_url": "/f"}),
			patch.object(chat.audio_service, "transcribe_audio_file", return_value={"success": True, "text": "hello"}),
			patch.object(chat.audio_service, "create_audio_user_message"),
			patch.object(chat.frappe.db, "set_value"),
			patch.object(chat.frappe.db, "get_value", return_value="x"),
			patch.object(chat, "run_agent_sync", return_value={}) as run,
		):
			cm.return_value.create_new_conversation.return_value = conv
			msg = MagicMock()
			msg.name = "MSG-1"
			with patch.object(chat.frappe, "get_doc", side_effect=[MagicMock(), msg]):
				chat.upload_audio_and_transcribe_web("a.webm", "QUJD", agent="ag")
		self.assertTrue(run.call_args.kwargs.get("skip_user_message"))


class TestRealtimeModelSeeded(unittest.TestCase):
	def test_catalogue_has_speech_to_speech_models(self):
		from huf.ai.model_catalogue import MODELS

		s2s = {m["model_name"] for m in MODELS if "Speech-to-Speech" in (m.get("modalities") or "")}
		self.assertTrue("gpt-realtime" in s2s, "gpt-realtime missing from the Speech-to-Speech catalogue")
		self.assertTrue("gpt-realtime-mini" in s2s, "gpt-realtime-mini missing from the Speech-to-Speech catalogue")


class TestVoiceEnginesSeededOnInstall(unittest.TestCase):
	def test_after_install_seeds_voice_engines(self):
		# A fresh site only gets Voice Engine rows if after_install seeds them
		# (after_migrate alone left new-site with none). Static check here; the
		# live new-site check is in the round 6 evidence.
		import inspect

		from huf import install

		self.assertIn("seed_voice_engines()", inspect.getsource(install.after_install))
