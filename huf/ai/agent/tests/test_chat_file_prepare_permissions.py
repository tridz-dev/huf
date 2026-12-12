"""B-04: prepare_message_with_file_web agent-access/upload checks and OCR file read permission.

Pure mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_chat_file_prepare_permissions
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import ocr_engine
from huf.ai.agent import chat


def _throw(msg, exc=frappe.ValidationError, *a, **k):
	raise exc(msg)


def _agent(allow_file_upload=1):
	return SimpleNamespace(name="Agent A", get=lambda k, d=None: {"allow_file_upload": allow_file_upload}.get(k, d))


class TestPrepareMessageWithFilePermissions(unittest.TestCase):
	def _run(self, access_error=None, allow_file_upload=1, conversation_error=None):
		calls = {}

		def fake_access(agent_doc, user=None):
			calls["access"] = True
			if access_error:
				raise access_error

		def fake_ensure(agent, conversation=None):
			calls["ensure"] = True
			raise conversation_error or RuntimeError("past permission gates")

		with patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat.frappe, "throw", side_effect=_throw), \
			patch.object(chat, "_", side_effect=lambda m: m), \
			patch.object(chat.frappe, "get_doc", return_value=_agent(allow_file_upload)), \
			patch.object(chat, "assert_agent_access", side_effect=fake_access), \
			patch.object(chat, "_ensure_web_chat_conversation", side_effect=fake_ensure):
			try:
				res = chat.prepare_message_with_file_web(agent="Agent A", file_id="FILE-1")
			except Exception as exc:
				return exc, calls, None
			return None, calls, res

	def test_agent_access_denied_blocks_staged_file(self):
		exc, calls, _ = self._run(access_error=frappe.PermissionError("no"))
		self.assertIsInstance(exc, frappe.PermissionError)
		self.assertNotIn("ensure", calls)

	def test_uploads_disabled_blocks_staged_file(self):
		exc, calls, res = self._run(allow_file_upload=0)
		self.assertIsNone(exc)
		self.assertFalse(res["success"])
		self.assertNotIn("ensure", calls)

	def test_allowed_agent_proceeds_to_conversation_step(self):
		exc, calls, _ = self._run()
		self.assertIsInstance(exc, RuntimeError)
		self.assertTrue(calls.get("access"))
		self.assertTrue(calls.get("ensure"))


class TestStagedFileReadPermission(unittest.TestCase):
	def test_unreadable_staged_file_is_refused(self):
		doc = SimpleNamespace(name="F1", owner="u@example.com", attached_to_doctype=None, attached_to_name=None)
		with patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat.frappe, "get_doc", return_value=doc), \
			patch.object(chat.frappe, "throw", side_effect=_throw), \
			patch.object(chat, "_", side_effect=lambda m: m), \
			patch.object(chat, "can_read_file", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				chat._load_staged_chat_file("F1", "Agent A")


class TestOcrResolveFileDoc(unittest.TestCase):
	def _doc(self):
		return SimpleNamespace(name="F-OTHER", file_url="/private/files/x.png")

	def test_file_id_without_read_permission_is_refused(self):
		with patch.object(ocr_engine.frappe, "get_doc", return_value=self._doc()), \
			patch("huf.permissions.can_read_file", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				ocr_engine._resolve_file_doc(file_id="F-OTHER")

	def test_file_url_without_read_permission_is_refused(self):
		with patch.object(ocr_engine.frappe, "get_doc", return_value=self._doc()), \
			patch.object(ocr_engine.frappe, "db", MagicMock(**{"get_value.return_value": "F-OTHER"})), \
			patch("huf.permissions.can_read_file", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				ocr_engine._resolve_file_doc(file_url="/private/files/x.png")

	def test_readable_file_is_returned(self):
		doc = self._doc()
		with patch.object(ocr_engine.frappe, "get_doc", return_value=doc), \
			patch("huf.permissions.can_read_file", return_value=True):
			self.assertIs(ocr_engine._resolve_file_doc(file_id="F-OTHER"), doc)
