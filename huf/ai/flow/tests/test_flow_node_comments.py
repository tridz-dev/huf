# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""T05-PR13: node-level comments on a flow (list/add API, orphan flagging, permission gates).

Bench-less: ``frappe`` is stubbed by the pytest plugin and every database or permission call is patched.
"""

import html
import importlib.util
import json
import pathlib
import unittest
from unittest.mock import MagicMock, patch

import frappe


def _load_api():
	"""Import ``huf/ai/flow/api.py`` with ``frappe.whitelist`` as a no-op: the bench-less stub turns decorators into mocks."""
	path = pathlib.Path(__file__).resolve().parents[1] / "api.py"
	saved = frappe.whitelist
	frappe.whitelist = lambda *args, **kwargs: (lambda func: func)
	try:
		spec = importlib.util.spec_from_file_location("huf_flow_api_node_comments_under_test", path)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	finally:
		frappe.whitelist = saved
	return module


flow_api = _load_api()
GRAPH = json.dumps({"nodes": [{"id": "n1"}, {"id": "n2"}], "edges": []})


class PermissionDenied(Exception):
	pass


class NotFound(Exception):
	pass


class Invalid(Exception):
	pass


def _throw(message, exc=None, *args, **kwargs):
	raise (exc or Invalid)(message)


class _Base(unittest.TestCase):
	def setUp(self):
		# frappe is a bench-less MagicMock stub: give the api real exception types to raise and catch.
		frappe.PermissionError = PermissionDenied
		frappe.DoesNotExistError = NotFound
		frappe.ValidationError = Invalid
		patchers = {
			"exists": patch("frappe.db.exists", return_value=True),
			# A real bench database lacks the node_id column until the patch runs; the stub reports it present.
			"has_column": patch("frappe.db.has_column", return_value=True),
			"tz": patch("frappe.utils.get_system_timezone", return_value="UTC"),
			"get_value": patch("frappe.db.get_value", return_value=GRAPH),
			"has_permission": patch("frappe.has_permission", return_value=True),
			"throw": patch("frappe.throw", side_effect=_throw),
			"guard": patch("huf.ai.flow.runs.access.require_flow_read"),
			"guard_flow": patch("huf.ai.flow.app_scope.api_guards.guard_flow"),
		}
		self.m = {}
		for name, p in patchers.items():
			self.m[name] = p.start()
			self.addCleanup(p.stop)


class TestListNodeComments(_Base):
	def test_returns_node_comments_oldest_first_and_flags_orphans(self):
		rows = [
			{
				"name": "c1",
				"content": "check this",
				"owner": "a@x",
				"creation": "2026-01-01 10:00:00",
				"node_id": "n1",
			},
			{
				"name": "c2",
				"content": "gone",
				"owner": "b@x",
				"creation": "2026-01-02 10:00:00",
				"node_id": "old",
			},
		]
		with patch("frappe.get_all", return_value=rows) as get_all:
			out = flow_api.list_node_comments("FLOW-1")
		filters = get_all.call_args.kwargs["filters"]
		self.assertEqual(filters["reference_doctype"], "Flow Definition")
		self.assertEqual(filters["reference_name"], "FLOW-1")
		self.assertEqual(filters["node_id"], ["is", "set"])
		self.assertEqual(get_all.call_args.kwargs["order_by"], "creation asc")
		self.assertEqual([c["name"] for c in out], ["c1", "c2"])
		self.assertFalse(out[0]["orphaned"])
		self.assertTrue(out[1]["orphaned"])

	def test_single_node_filter(self):
		with patch("frappe.get_all", return_value=[]) as get_all:
			flow_api.list_node_comments("FLOW-1", node_id="n2")
		self.assertEqual(get_all.call_args.kwargs["filters"]["node_id"], "n2")

	def test_read_requires_flow_read_permission(self):
		self.m["guard_flow"].side_effect = PermissionDenied("denied")
		with patch("frappe.get_all", return_value=[]) as get_all:
			with self.assertRaises(PermissionDenied):
				flow_api.list_node_comments("FLOW-1")
		get_all.assert_not_called()
		self.m["guard_flow"].assert_called_with("FLOW-1", "view")

	def test_unknown_flow_is_not_found(self):
		self.m["exists"].return_value = False
		with self.assertRaises(NotFound):
			flow_api.list_node_comments("NOPE")

	def test_unreadable_definition_marks_everything_orphaned(self):
		self.m["get_value"].return_value = "{not json"
		with patch(
			"frappe.get_all", return_value=[{"name": "c", "node_id": "n1", "content": "", "creation": None}]
		):
			out = flow_api.list_node_comments("FLOW-1")
		self.assertTrue(out[0]["orphaned"])


class TestNodeCommentColumn(_Base):
	def test_missing_column_that_cannot_be_added_lists_nothing(self):
		with (
			patch("huf.ai.flow.comments.api.ensure_node_comment_field", return_value=False),
			patch("frappe.get_all") as get_all,
		):
			self.assertEqual(flow_api.list_node_comments("FLOW-1"), [])
		get_all.assert_not_called()

	def test_ensure_adds_field_only_when_column_is_missing(self):
		from huf.ai.flow.comments import api as comments_api

		with (
			patch("frappe.db.has_column", side_effect=[False, True]),
			patch("frappe.clear_cache"),
			patch("frappe.custom.doctype.custom_field.custom_field.create_custom_fields") as create,
		):
			self.assertTrue(comments_api.ensure_node_comment_field())
		create.assert_called_once()
		with (
			patch("frappe.db.has_column", return_value=True),
			patch("frappe.custom.doctype.custom_field.custom_field.create_custom_fields") as create,
		):
			self.assertTrue(comments_api.ensure_node_comment_field())
		create.assert_not_called()


class TestAddNodeComment(_Base):
	def _insert(self):
		doc = MagicMock(name="comment", content="", owner="a@x", creation="2026-01-01 10:00:00")
		doc.name = "COMMENT-1"
		return doc

	def test_adds_escaped_comment_on_live_node(self):
		doc = self._insert()
		with (
			patch("frappe.utils.escape_html", side_effect=html.escape),
			patch("frappe.get_doc", return_value=doc) as get_doc,
		):
			out = flow_api.add_node_comment("FLOW-1", "n1", "  <b>hi</b>  ")
		fields = get_doc.call_args.args[0]
		self.assertEqual(fields["doctype"], "Comment")
		self.assertEqual(fields["comment_type"], "Comment")
		self.assertEqual(fields["reference_doctype"], "Flow Definition")
		self.assertEqual(fields["reference_name"], "FLOW-1")
		self.assertEqual(fields["node_id"], "n1")
		self.assertEqual(fields["content"], "&lt;b&gt;hi&lt;/b&gt;")
		doc.insert.assert_called_once_with(ignore_permissions=True)
		self.assertEqual(out["name"], "COMMENT-1")
		self.assertEqual(out["node_id"], "n1")
		self.assertFalse(out["orphaned"])

	def test_edit_access_is_required(self):
		self.m["guard_flow"].side_effect = PermissionDenied("denied")
		with patch("frappe.get_doc") as get_doc:
			with self.assertRaises(PermissionDenied):
				flow_api.add_node_comment("FLOW-1", "n1", "hello")
		get_doc.assert_not_called()
		self.m["guard_flow"].assert_called_with("FLOW-1", "edit")

	def test_write_on_flow_or_create_on_comment_is_needed(self):
		self.m["has_permission"].return_value = False
		with patch("frappe.get_doc") as get_doc:
			with self.assertRaises(PermissionDenied):
				flow_api.add_node_comment("FLOW-1", "n1", "hello")
		get_doc.assert_not_called()

	def test_comment_create_permission_alone_is_enough(self):
		def perm(doctype, ptype, doc=None):
			return doctype == "Comment"

		self.m["has_permission"].side_effect = perm
		with patch("frappe.get_doc", return_value=self._insert()) as get_doc:
			flow_api.add_node_comment("FLOW-1", "n1", "hello")
		get_doc.assert_called_once()

	def test_node_must_exist_in_flow(self):
		with patch("frappe.get_doc") as get_doc:
			with self.assertRaises(Invalid):
				flow_api.add_node_comment("FLOW-1", "missing", "hello")
		get_doc.assert_not_called()

	def test_empty_and_oversized_comments_are_refused(self):
		for bad in ("", "   ", None):
			with self.subTest(content=bad), patch("frappe.get_doc") as get_doc:
				with self.assertRaises(Invalid):
					flow_api.add_node_comment("FLOW-1", "n1", bad)
				get_doc.assert_not_called()
		with patch("frappe.get_doc") as get_doc:
			with self.assertRaises(Invalid):
				flow_api.add_node_comment("FLOW-1", "n1", "x" * (flow_api.NODE_COMMENT_MAX_LENGTH + 1))
			get_doc.assert_not_called()

	def test_length_limit_is_inclusive(self):
		with patch("frappe.get_doc", return_value=self._insert()):
			flow_api.add_node_comment("FLOW-1", "n1", "x" * flow_api.NODE_COMMENT_MAX_LENGTH)


class TestLiveNodeIds(unittest.TestCase):
	def test_reads_ids_and_skips_malformed_nodes(self):
		raw = json.dumps({"nodes": [{"id": "a"}, {"id": ""}, "junk", {"type": "x"}, {"id": "b"}]})
		with patch("frappe.db.get_value", return_value=raw):
			self.assertEqual(flow_api._live_node_ids("F"), {"a", "b"})

	def test_missing_definition_has_no_nodes(self):
		with patch("frappe.db.get_value", return_value=None):
			self.assertEqual(flow_api._live_node_ids("F"), set())
