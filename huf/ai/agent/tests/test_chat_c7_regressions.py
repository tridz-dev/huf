import inspect
import re
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.agent import chat


class TestChatC7Regressions(IntegrationTestCase):
	def test_no_underscore_unpacking_shadows_translation(self):
		src = inspect.getsource(chat)
		self.assertIsNone(re.search(r"^\s*_\s*,\s*\w+\s*=", src, re.M))

	def test_trashed_conversation_rejects_send(self):
		doc = MagicMock()
		doc.is_active = 1
		doc.status = "Trashed"
		doc.get.side_effect = lambda k, d=None: getattr(doc, k, d)
		with patch.object(chat.frappe, "get_doc", return_value=doc), patch.object(
			chat, "run_agent_sync"
		) as run, patch.object(chat.frappe, "log_error"):
			with self.assertRaises(frappe.ValidationError):
				chat.send_message_to_conversation("c1", "hi")
			run.assert_not_called()
