from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from huf.ai.agent import chat


def _file(name, fname):
	return SimpleNamespace(name=name, file_name=fname, file_url=f"/private/files/{fname}")


class TestExtraImages(IntegrationTestCase):
	def test_extra_images_attached_to_message(self):
		files = {"F2": _file("F2", "b.png"), "F3": _file("F3", "c.jpg")}
		with patch.object(chat, "_load_staged_chat_file", side_effect=lambda i, a: files[i]), patch.object(
			chat.frappe.db, "set_value"
		) as sv:
			payload, err = chat._attach_extra_images('["F2", "F3"]', "ag", "MSG1")
		self.assertIsNone(err)
		self.assertEqual([p["file_id"] for p in payload], ["F2", "F3"])
		self.assertEqual(sv.call_count, 2)
		self.assertEqual(sv.call_args[0][2]["attached_to_name"], "MSG1")

	def test_non_image_extra_rejected(self):
		with patch.object(chat, "_load_staged_chat_file", return_value=_file("F2", "r.docx")), patch.object(
			chat.frappe.db, "set_value"
		):
			payload, err = chat._attach_extra_images(["F2"], "ag", "MSG1")
		self.assertFalse(err["success"])

	def test_too_many_extras_rejected(self):
		_, err = chat._attach_extra_images([f"F{i}" for i in range(chat.MAX_EXTRA_IMAGES + 1)], "ag", "M")
		self.assertFalse(err["success"])


class TestGetMessageAttachments(IntegrationTestCase):
	def test_returns_only_owned_messages_files(self):
		def fake_get_all(doctype, **kw):
			if doctype == "Agent Message":
				return [SimpleNamespace(name="M1", conversation="C1"), SimpleNamespace(name="M2", conversation="C2")]
			return [SimpleNamespace(name="F1", file_url="/private/files/a.png", file_name="a.png", attached_to_name="M1")]

		owners = {"C1": "u@x.com", "C2": "other@x.com"}
		with patch.object(chat.frappe, "get_all", side_effect=fake_get_all), patch.object(
			chat.frappe.db, "get_value", side_effect=lambda dt, n, f: owners[n]
		), patch.object(chat.frappe, "get_roles", return_value=["Desk User"]), patch.object(
			chat.frappe, "session", SimpleNamespace(user="u@x.com")
		):
			out = chat.get_message_attachments('["M1", "M2"]')
		self.assertEqual(list(out), ["M1"])
		self.assertEqual(out["M1"][0]["is_image"], 1)
