"""Regression tests for generic CRUD tool handlers used by Data Table tools (mocked, no site data needed)."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.handlers import crud

CTX = {"conversation_id": "c1", "agent_run_id": "r1", "agent_name": "a", "call_id": "call_1__thought__x"}


def _meta():
	fields = {"qty": SimpleNamespace(fieldtype="Int"), "title": SimpleNamespace(fieldtype="Data")}
	m = MagicMock()
	m.get_field.side_effect = fields.get
	return m


class TestDataTableToolHandlers(unittest.TestCase):
	def setUp(self):
		for target, kw in (
			("huf.ai.handlers.crud._check_doctype_allowed", {"return_value": (None, None)}),
			("huf.ai.handlers.crud.commit_if_background", {}),
			("huf.ai.handlers.crud.frappe.get_meta", {"return_value": _meta()}),
		):
			p = patch(target, **kw)
			p.start()
			self.addCleanup(p.stop)

	def test_update_strips_internal_keys(self):
		doc = MagicMock(modified="m", title="T")
		doc.name = "X1"
		with patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc", return_value=doc):
			res = crud.handle_update_document(document_id="X1", reference_doctype="QA", title="T", **CTX)
		self.assertTrue(res["success"])
		self.assertEqual(set(res["result"]), {"name", "modified", "title"})
		set_keys = [c.args[0] for c in doc.set.call_args_list]
		self.assertEqual(set_keys, ["title"])

	def test_create_rejects_non_numeric_and_strips_ctx(self):
		with patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc") as gd:
			res = crud.handle_create_document(reference_doctype="QA", qty="abc", **CTX)
			self.assertFalse(res["success"])
			self.assertIn("'qty' must be a number", res["error"])
			gd.assert_not_called()
			gd.return_value = MagicMock(creation="c")
			crud.handle_create_document(reference_doctype="QA", qty="5", **CTX)
			sent = gd.call_args.args[0]
			self.assertEqual(sent["qty"], "5")
			self.assertFalse(set(CTX) & set(sent))

	def test_update_rejects_non_numeric(self):
		with patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc") as gd:
			res = crud.handle_update_document(document_id="X1", reference_doctype="QA", qty="abc")
		self.assertFalse(res["success"])
		gd.assert_not_called()

	def test_not_found_wording(self):
		with patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": False})):
			res = crud.handle_update_document(document_id="99999", reference_doctype="QA", title="x")
		self.assertIn("No QA record with id '99999' exists", res["error"])
