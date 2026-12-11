"""DB-backed check of the chat history list filter: a conversation with no channel is a plain chat."""

import frappe
from frappe.tests.utils import FrappeTestCase

# Mirrors frontend/src/services/chatApi.ts HISTORY_CHANNELS. The empty string makes Frappe compile
# the filter to ifnull(channel, '') in (...), so a NULL or blank channel is listed too.
HISTORY_CHANNELS = ["Chat", "elevenlabs_voice", "realtime_voice", ""]


class TestConversationHistoryChannels(FrappeTestCase):
	def _conversation(self, channel):
		agent = frappe.get_all("Agent", pluck="name", limit=1)
		if not agent:
			self.skipTest("no Agent on this site")
		doc = frappe.get_doc({"doctype": "Agent Conversation", "agent": agent[0], "title": f"hist-{channel}", "session_id": frappe.generate_hash(length=10)})
		doc.insert(ignore_permissions=True)
		frappe.db.set_value("Agent Conversation", doc.name, "channel", channel, update_modified=False)
		return doc.name

	def _listed(self, filters):
		return set(frappe.get_list("Agent Conversation", filters=filters, pluck="name", ignore_permissions=True, limit_page_length=0))

	def test_null_and_blank_channel_are_listed_but_other_channels_are_not(self):
		null_conv = self._conversation(None)
		blank_conv = self._conversation("")
		chat_conv = self._conversation("Chat")
		voice_conv = self._conversation("realtime_voice")
		other_conv = self._conversation("whatsapp")

		old = self._listed([["channel", "in", HISTORY_CHANNELS[:-1]]])
		self.assertNotIn(null_conv, old, "the old filter drops a NULL channel")

		listed = self._listed([["channel", "in", HISTORY_CHANNELS]])
		for name in (null_conv, blank_conv, chat_conv, voice_conv):
			self.assertIn(name, listed)
		self.assertNotIn(other_conv, listed)
