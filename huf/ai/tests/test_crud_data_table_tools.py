"""Regression tests for generic CRUD tool handlers used by Data Table tools (mocked, no site data needed)."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.handlers import crud

CTX = {"conversation_id": "c1", "agent_run_id": "r1", "agent_name": "a", "call_id": "call_1__thought__x"}


def _meta():
	fields = {"qty": SimpleNamespace(fieldtype="Int"), "price": SimpleNamespace(fieldtype="Currency"),
		"pct": SimpleNamespace(fieldtype="Percent"), "weight": SimpleNamespace(fieldtype="Float"), "title": SimpleNamespace(fieldtype="Data")}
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
			self.assertEqual(sent["qty"], 5)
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

	def test_create_keeps_context_named_real_field(self):
		fields = {"agent_name": SimpleNamespace(fieldtype="Data")}
		meta = MagicMock()
		meta.get_field.side_effect = fields.get
		with patch("huf.ai.handlers.crud.frappe.get_meta", return_value=meta), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc") as gd:
			gd.return_value = MagicMock(creation="c")
			crud.handle_create_document(reference_doctype="Agent", agent_name="Sales Bot", call_id="call_1")
		sent = gd.call_args.args[0]
		self.assertEqual(sent["agent_name"], "Sales Bot")
		self.assertNotIn("call_id", sent)

	def _agent_meta(self):
		fields = {"agent_name": SimpleNamespace(fieldtype="Data"), "description": SimpleNamespace(fieldtype="Data")}
		meta = MagicMock()
		meta.get_field.side_effect = fields.get
		return meta

	def _merged(self, model_args):
		from huf.ai import sdk_tools

		ctx = {"agent_name": "Runner", "conversation_id": "c1", "agent_run_id": "r1"}
		return sdk_tools._merge_run_context(dict(model_args), ctx)

	def test_update_strips_harness_injected_agent_name_on_agent_doctype(self):
		doc = MagicMock(modified="m")
		doc.name = "Sales Bot"
		args = self._merged({"document_id": "Sales Bot", "reference_doctype": "Agent", "description": "d"})
		self.assertEqual(args["agent_name"], "Runner")
		with patch("huf.ai.handlers.crud.frappe.get_meta", return_value=self._agent_meta()), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc", return_value=doc):
			crud.handle_update_document(**args)
		self.assertEqual([c.args[0] for c in doc.set.call_args_list], ["description"])

	def test_update_keeps_model_sent_agent_name(self):
		doc = MagicMock(modified="m")
		doc.name = "Sales Bot"
		args = self._merged({"document_id": "Sales Bot", "reference_doctype": "Agent", "agent_name": "Renamed"})
		with patch("huf.ai.handlers.crud.frappe.get_meta", return_value=self._agent_meta()), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc", return_value=doc):
			crud.handle_update_document(**args)
		doc.set.assert_any_call("agent_name", "Renamed")

	def _create(self, model_args):
		args = self._merged(model_args)
		with patch("huf.ai.handlers.crud.frappe.get_meta", return_value=self._agent_meta()), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc") as gd:
			gd.return_value = MagicMock(creation="c")
			crud.handle_create_document(**args)
		return gd.call_args.args[0]

	def test_create_doc_wrapper_keeps_model_agent_name(self):
		sent = self._create({"reference_doctype": "Agent", "doc": {"agent_name": "Sales Bot"}})
		self.assertEqual(sent["agent_name"], "Sales Bot")
		self.assertNotIn("_huf_injected_keys", sent)

	def test_create_doc_cannot_override_injected_marker(self):
		sent = self._create({"reference_doctype": "Agent", "doc": {"description": "d", "_huf_injected_keys": []}})
		self.assertNotIn("agent_name", sent)
		self.assertNotIn("_huf_injected_keys", sent)

	def test_update_data_cannot_carry_marker(self):
		doc = MagicMock(modified="m")
		doc.name = "X"
		with patch("huf.ai.handlers.crud.frappe.get_meta", return_value=self._agent_meta()), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc", return_value=doc):
			crud.handle_update_document(document_id="X", reference_doctype="Agent",
				data={"description": "d", "agent_name": "N", "_huf_injected_keys": ["description"]})
		doc.set.assert_any_call("description", "d")
		for c in doc.set.call_args_list:
			self.assertNotEqual(c.args[0], "_huf_injected_keys")

	def test_create_does_not_fill_agent_name_from_harness(self):
		args = self._merged({"reference_doctype": "Agent", "description": "d"})
		with patch("huf.ai.handlers.crud.frappe.get_meta", return_value=self._agent_meta()), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc") as gd:
			gd.return_value = MagicMock(creation="c")
			crud.handle_create_document(**args)
		sent = gd.call_args.args[0]
		self.assertNotIn("agent_name", sent)
		self.assertNotIn("_huf_injected_keys", sent)

class TestNumericCoercion(unittest.TestCase):
	def setUp(self):
		p = patch("huf.ai.tools.numeric_fields.frappe.get_meta", return_value=_meta())
		p.start()
		self.addCleanup(p.stop)

	def test_rejects_every_numeric_type(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		for field in ("qty", "price", "pct", "weight"):
			for bad in ("abc", "12abc", "nan", "inf", True, [1], {"a": 1}):
				self.assertIn("must be a number", c("QA", {field: bad}) or "", (field, bad))

	def test_int_rejects_fraction_and_coerces_clean_strings(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		self.assertIn("whole number", c("QA", {"qty": 2.5}))
		self.assertIn("whole number", c("QA", {"qty": "2.5"}))
		v = {"qty": "7", "price": "1,200.50", "pct": 12, "weight": " 3 ", "title": "x"}
		self.assertIsNone(c("QA", v))
		self.assertEqual(v, {"qty": 7, "price": 1200.5, "pct": 12, "weight": 3.0, "title": "x"})

	def test_ambiguous_commas_are_rejected_not_silently_merged(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		for bad in ("1,5", "1,2,3", "12,34", "1,2345", ",5", "1,200,"):
			v = {"price": bad}
			self.assertIn("must be a number", c("QA", v) or "", bad)
			self.assertEqual(v["price"], bad)
		v = {"price": "1,234,567.5", "qty": "-2,000"}
		self.assertIsNone(c("QA", v))
		self.assertEqual(v, {"price": 1234567.5, "qty": -2000})

	def test_overflow_returns_an_error_instead_of_crashing(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		for field in ("qty", "price"):
			self.assertIn("must be a number", c("QA", {field: 10**400}) or "")
		self.assertIn("must be a number", c("QA", {"qty": "1e999"}) or "")

	def test_meta_failure_is_logged_not_silent(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		with patch("huf.ai.tools.numeric_fields.frappe.get_meta", side_effect=RuntimeError("db down")), \
			patch("huf.ai.tools.numeric_fields.frappe.log_error") as log:
			self.assertIsNone(c("QA", {"qty": "abc"}))
		log.assert_called_once()

	def test_create_document_checks_permission_before_field_validation(self):
		from huf.ai.tools import functions as f
		with patch("huf.ai.tools.functions._check_doctype_allowed", return_value=(None, None)), \
			patch("huf.ai.tools.numeric_fields.frappe.get_meta", return_value=_meta()), \
			patch("huf.ai.tools.functions.frappe.has_permission", return_value=False):
			res = f.create_document("QA", {"qty": "abc"})
		self.assertTrue(res.get("permission_denied"))
		self.assertNotIn("must be a number", res["error"])
		with patch("huf.ai.tools.functions._check_doctype_allowed", return_value=(None, None)), \
			patch("huf.ai.tools.functions.frappe.has_permission", return_value=False):
			self.assertTrue(f.create_document("QA", None).get("permission_denied"))

	def test_empty_and_none_left_alone(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		v = {"qty": "", "price": None}
		self.assertIsNone(c("QA", v))
		self.assertEqual(v, {"qty": "", "price": None})

	def test_child_table_rows_checked(self):
		from huf.ai.tools.numeric_fields import coerce_numeric_values as c
		parent = MagicMock()
		parent.get_field.side_effect = {"items": SimpleNamespace(fieldtype="Table", options="Child")}.get
		child = _meta()
		with patch("huf.ai.tools.numeric_fields.frappe.get_meta", side_effect=lambda d: parent if d == "P" else child):
			self.assertIn("items: Field 'qty'", c("P", {"items": [{"qty": "x"}]}))

	def test_set_value_rejects_non_numeric(self):
		with patch("huf.ai.handlers.crud._check_doctype_allowed", return_value=(None, None)), \
			patch("huf.ai.handlers.crud.frappe.get_meta", return_value=_meta()), \
			patch("huf.ai.handlers.crud.frappe.db", MagicMock(**{"get_value.return_value": "X1"})), \
			patch("huf.ai.handlers.crud.frappe.has_permission", return_value=True), \
			patch("huf.ai.handlers.crud.frappe.get_doc") as gd:
			res = crud.handle_set_value(doctype="QA", filters={"name": "X1"}, fieldname="qty", value="abc")
		self.assertFalse(res["success"])
		gd.assert_not_called()

	def test_bulk_create_and_update_reject_non_numeric(self):
		from huf.ai.tools import functions as f
		with patch("huf.ai.tools.functions._check_doctype_allowed", return_value=(None, None)), \
			patch("huf.ai.tools.numeric_fields.frappe.get_meta", return_value=_meta()), \
			patch("huf.ai.tools.functions.frappe.has_permission", return_value=True), \
			patch("huf.ai.tools.functions.frappe.db", MagicMock(**{"exists.return_value": True})), \
			patch("huf.ai.tools.functions.frappe.get_doc") as gd:
			res = f.create_documents("QA", [{"qty": "abc"}])
			self.assertFalse(res["success"])
			self.assertIn("must be a number", res["errors"][0]["error"])
			gd.return_value.save.assert_not_called()
			res = f.update_documents("QA", [{"document_id": "X1", "qty": "abc"}])
			self.assertFalse(res["success"])
			self.assertIn("must be a number", res["errors"][0]["error"])
			gd.return_value.save.assert_not_called()
