"""The _huf_injected_keys marker must reach only CRUD handlers and never be model-controlled."""
import unittest
from types import SimpleNamespace

from huf.ai import sdk_tools
from huf.ai.handlers import crud
from huf.ai.tools import invocation


def _other_handler(**kwargs):
	return kwargs


class TestInjectedKeysMarker(unittest.TestCase):
	def test_sdk_merge_discards_model_supplied_marker(self):
		out = sdk_tools._merge_run_context({"_huf_injected_keys": ["title"]}, {})
		self.assertNotIn("_huf_injected_keys", out)

	def test_invocation_merge_discards_model_supplied_marker(self):
		ctx = SimpleNamespace(conversation_id=None, agent_run_id=None, agent_name=None, call_id=None)
		out = invocation._merge_run_context({"_huf_injected_keys": ["title"]}, ctx)
		self.assertNotIn("_huf_injected_keys", out)

	def test_marker_still_recorded_when_injected(self):
		ctx = SimpleNamespace(tool_call_id="call_1")
		out = sdk_tools._merge_run_context({"_huf_injected_keys": ["title"]}, ctx)
		self.assertEqual(out["_huf_injected_keys"], ["call_id"])

	def test_non_crud_handler_never_sees_marker(self):
		args = {"a": 1, "_huf_injected_keys": ["call_id"]}
		out = invocation.drop_injected_marker(args, _other_handler)
		self.assertNotIn("_huf_injected_keys", out)
		self.assertIn("_huf_injected_keys", args)  # input not mutated

	def test_crud_handler_keeps_marker(self):
		args = {"_huf_injected_keys": ["agent_name"]}
		out = invocation.drop_injected_marker(args, crud.handle_update_document)
		self.assertIn("_huf_injected_keys", out)


class TestMarkerRobustness(unittest.TestCase):
	def test_wrapped_crud_handler_keeps_marker(self):
		import functools

		from huf.ai.handlers import crud
		from huf.ai.tools.invocation import drop_injected_marker

		@functools.wraps(crud.handle_create_document)
		def wrapper(**kw):
			return kw

		args = {"_huf_injected_keys": ["agent_name"]}
		self.assertIn("_huf_injected_keys", drop_injected_marker(dict(args), wrapper))

	def test_invocation_overwrites_model_call_id_and_marks_it(self):
		from types import SimpleNamespace

		from huf.ai.tools.invocation import _merge_run_context

		ctx = SimpleNamespace(conversation_id=None, agent_run_id=None, agent_name=None, call_id="real")
		out = _merge_run_context({"call_id": "forged"}, ctx)
		self.assertEqual(out["call_id"], "real")
		self.assertIn("call_id", out["_huf_injected_keys"])
