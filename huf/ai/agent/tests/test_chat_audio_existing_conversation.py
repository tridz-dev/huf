"""upload_audio_and_transcribe_web on an EXISTING conversation must allocate a fresh conversation_index.

The voice message used to be inserted without an index (Int default 0), which collided with the
conversation's first message on the unique (conversation, conversation_index) key: HTTP 417.

Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_chat_audio_existing_conversation
"""

import base64
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.agent import chat
from huf.testing.factories import make_agent, make_agent_conversation

B64 = base64.b64encode(b"RIFFfakeaudio").decode()


class TestAudioUploadExistingConversation(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.agent = make_agent()
		self.conv = make_agent_conversation(agent=self.agent.name)

	def _upload(self, conversation=None):
		with patch.object(chat.audio_service, "save_audio_upload", return_value={"file_id": None, "file_url": None}), \
			patch.object(chat.audio_service, "transcribe_audio_file", return_value={"success": True, "text": "hello"}):
			return chat.upload_audio_and_transcribe_web(
				"a.webm", B64, self.agent.name, conversation=conversation, transcribe_only=True
			)

	def _indexes(self, conversation):
		return frappe.get_all(
			"Agent Message", filters={"conversation": conversation}, pluck="conversation_index",
			order_by="conversation_index asc",
		)

	def test_existing_conversation_gets_next_index(self):
		first = self._upload(self.conv.name)
		second = self._upload(self.conv.name)

		self.assertTrue(first["success"] and second["success"])
		self.assertEqual(first["conversation_id"], self.conv.name)
		self.assertEqual(self._indexes(self.conv.name), [1, 2])
		self.assertEqual(frappe.db.get_value("Agent Message", second["message_id"], "content"), "hello")

	def test_appends_after_existing_text_messages(self):
		for index in (1, 2, 3):
			frappe.get_doc({
				"doctype": "Agent Message", "conversation": self.conv.name, "role": "user",
				"content": f"m{index}", "conversation_index": index,
			}).insert(ignore_permissions=True)

		result = self._upload(self.conv.name)

		self.assertEqual(frappe.db.get_value("Agent Message", result["message_id"], "conversation_index"), 4)

	def test_new_conversation_still_works(self):
		result = self._upload()

		self.assertTrue(result["success"])
		self.assertEqual(self._indexes(result["conversation_id"]), [1])
