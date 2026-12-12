# Copyright (c) 2026, Huf and Contributors
# See license.txt

"""T0: sdk_tools helpers on fakes (no DB, no network, no LLM)."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai import sdk_tools as st


class TestMergeRunContext(unittest.TestCase):
	CTX = {"conversation_id": "C1", "agent_run_id": "R1", "agent_name": "A1"}

	def test_missing_keys_are_injected_and_recorded(self):
		out = st._merge_run_context({}, dict(self.CTX))
		self.assertEqual((out["conversation_id"], out["agent_run_id"], out["agent_name"]), ("C1", "R1", "A1"))
		self.assertEqual(out["_huf_injected_keys"], ["conversation_id", "agent_run_id", "agent_name"])

	def test_model_value_wins_but_blank_and_none_do_not(self):
		out = st._merge_run_context(
			{"conversation_id": "MINE", "agent_run_id": "   ", "agent_name": None}, dict(self.CTX)
		)
		self.assertEqual(out["conversation_id"], "MINE")
		self.assertEqual(out["agent_run_id"], "R1")
		self.assertEqual(out["agent_name"], "A1")
		self.assertNotIn("conversation_id", out["_huf_injected_keys"])

	def test_tool_call_id_always_overwrites_model_call_id(self):
		ctx = SimpleNamespace(context=dict(self.CTX), tool_call_id="call_9")
		out = st._merge_run_context({"call_id": "forged"}, ctx)
		self.assertEqual(out["call_id"], "call_9")

	def test_unusable_context_injects_nothing(self):
		for ctx in (None, {}, SimpleNamespace(context="not a dict")):
			out = st._merge_run_context({"x": 1}, ctx)
			self.assertEqual(out, {"x": 1})


class TestGetFunctionFromName(unittest.TestCase):
	def setUp(self):
		p = patch.object(st.frappe, "logger", return_value=MagicMock())
		p.start()
		self.addCleanup(p.stop)

	def test_resolves_dotted_callable(self):
		self.assertIs(st.get_function_from_name("os.path.join"), __import__("os").path.join)

	def test_bad_inputs_return_none(self):
		for name in ("nodots", "no_such_module_xyz.fn", "os.path.nope", "os.sep", ""):
			self.assertIsNone(st.get_function_from_name(name), name)

	def test_app_provided_requires_hook_allow_set(self):
		with patch("huf.ai.tools.registry.get_hook_declared_function_paths", return_value={"os.path.join"}):
			self.assertIsNotNone(st.get_function_from_name("os.path.join", "App Provided"))
			self.assertIsNone(st.get_function_from_name("os.path.exists", "App Provided"))


class TestGetResultContext(unittest.TestCase):
	def _db(self, exists=True):
		return MagicMock(exists=MagicMock(return_value=exists))

	def test_missing_args_and_disallowed_doctype(self):
		self.assertFalse(st.handle_get_result_context("", "x")["success"])
		self.assertFalse(st.handle_get_result_context("Agent Tool Call", "")["success"])
		with patch.object(st.frappe, "log_error") as log:
			out = st.handle_get_result_context("User", "Administrator")
		self.assertFalse(out["success"])
		self.assertIn("not accessible", out["error"])
		log.assert_called_once()

	def test_not_found_and_permission_denied(self):
		with patch.object(st.frappe, "db", self._db(exists=False)):
			self.assertIn("not found", st.handle_get_result_context("Agent Tool Call", "X")["error"])
		with (
			patch.object(st.frappe, "db", self._db()),
			patch.object(st.frappe, "get_doc", return_value=SimpleNamespace()),
			patch.object(st.frappe, "has_permission", return_value=False),
		):
			out = st.handle_get_result_context("Agent Tool Call", "X")
		self.assertIn("permission", out["error"])

	def test_tool_call_payload_shape(self):
		doc = SimpleNamespace(tool="t", tool_args="{}", status="Completed", tool_result="r", error_message=None)
		with (
			patch.object(st.frappe, "db", self._db()),
			patch.object(st.frappe, "get_doc", return_value=doc),
			patch.object(st.frappe, "has_permission", return_value=True),
		):
			out = st.handle_get_result_context("Agent Tool Call", "X")
		self.assertEqual(out, {"success": True, "tool": "t", "tool_args": "{}", "status": "Completed",
			"tool_result": "r", "error_message": None})

	def test_artifact_payload_passes_offset_and_limit(self):
		doc = SimpleNamespace(artifact_type="File", summary="s", payload_file="/f", reference_doctype="D", reference_name="N")
		with (
			patch.object(st.frappe, "db", self._db()),
			patch.object(st.frappe, "get_doc", return_value=doc),
			patch.object(st.frappe, "has_permission", return_value=True),
			patch("huf.ai.context_artifacts.read_context_artifact_payload", return_value="body") as rd,
		):
			out = st.handle_get_result_context("Agent Context Artifact", "X", offset=5, limit=10)
		rd.assert_called_once_with(doc, offset=5, limit=10)
		self.assertEqual(out["payload"], "body")

	def test_unexpected_error_becomes_json_error_not_raise(self):
		with (
			patch.object(st.frappe, "db", MagicMock(exists=MagicMock(side_effect=RuntimeError("boom")))),
			patch.object(st.frappe, "get_traceback", return_value=""),
		):
			out = st.handle_get_result_context("Agent Tool Call", "X")
		self.assertEqual(out, {"success": False, "error": "boom"})


class TestSpecParametersSchema(unittest.TestCase):
	def test_empty_spec(self):
		self.assertEqual(st._spec_parameters_schema({}), {"type": "object", "properties": {}})

	def test_required_and_descriptions(self):
		spec = {"parameters": [
			{"fieldname": "a", "type": "string", "required": 1, "description": "A"},
			{"fieldname": "b", "type": "integer"},
		]}
		out = st._spec_parameters_schema(spec)
		self.assertEqual(out["required"], ["a"])
		self.assertEqual(out["properties"]["b"], {"type": "integer", "description": ""})


if __name__ == "__main__":
	unittest.main()
