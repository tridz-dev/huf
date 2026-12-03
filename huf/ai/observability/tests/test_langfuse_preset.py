"""Langfuse OTLP preset and attribute hints (T03-PR7).

Bench-less: pytest loads ``scripts/pytest_frappe_stub`` (see pyproject) when Frappe is absent.
"""

import base64
import sys
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.observability import otel_export as ox

PK, SK = "pk-lf-1234", "sk-lf-5678"


class LangfusePresetTests(unittest.TestCase):
	def test_preset_builds_endpoint_and_basic_auth(self):
		preset = ox.langfuse_preset(PK, SK)
		self.assertEqual(preset["otel_enabled"], 1)
		self.assertEqual(preset["otel_endpoint"], "https://cloud.langfuse.com/api/public/otel/v1/traces")
		token = base64.b64encode(f"{PK}:{SK}".encode()).decode()
		self.assertEqual(preset["otel_headers"], f"Authorization=Basic {token}")

	def test_headers_round_trip_through_parser(self):
		preset = ox.langfuse_preset(PK, SK)
		parsed = ox.parse_headers(preset["otel_headers"])
		self.assertEqual(list(parsed), ["Authorization"])
		self.assertTrue(parsed["Authorization"].startswith("Basic "))

	def test_regional_host_is_used_and_trailing_slash_trimmed(self):
		preset = ox.langfuse_preset(PK, SK, host="https://eu.cloud.langfuse.com/")
		self.assertEqual(preset["otel_endpoint"], "https://eu.cloud.langfuse.com/api/public/otel/v1/traces")

	def test_rejects_wrong_key_prefixes(self):
		with self.assertRaises(ValueError):
			ox.langfuse_preset(SK, PK)
		with self.assertRaises(ValueError):
			ox.langfuse_preset("", "")

	def test_rejects_plain_http_and_embedded_credentials(self):
		with self.assertRaises(ValueError):
			ox.langfuse_preset(PK, SK, host="http://langfuse.example.com")
		with self.assertRaises(ValueError):
			ox.langfuse_preset(PK, SK, host="https://user:pw@langfuse.example.com")

	def test_secret_key_never_in_endpoint(self):
		preset = ox.langfuse_preset(PK, SK)
		self.assertNotIn(SK, preset["otel_endpoint"])
		self.assertNotIn(PK, preset["otel_endpoint"])


class ApplyLangfusePresetTests(unittest.TestCase):
	def test_apply_writes_settings_and_masks_headers(self):
		password = MagicMock(name="frappe.utils.password")
		with patch.dict(sys.modules, {"frappe.utils.password": password}), patch.object(ox, "frappe") as fr:
			result = ox.apply_langfuse_preset(PK, SK)
		fr.db.set_single_value.assert_any_call("Agent Settings", "otel_enabled", 1)
		fr.db.set_single_value.assert_any_call(
			"Agent Settings", "otel_endpoint", "https://cloud.langfuse.com/api/public/otel/v1/traces"
		)
		password.set_encrypted_password.assert_called_once()
		args = password.set_encrypted_password.call_args.args
		self.assertEqual(args[3], "otel_headers")
		self.assertTrue(args[2].startswith("Authorization=Basic "))
		self.assertEqual(result["headers"], "***")
		self.assertNotIn(SK, str(result))

	def test_invalid_keys_write_nothing(self):
		with patch.object(ox, "frappe") as fr:
			with self.assertRaises(ValueError):
				ox.apply_langfuse_preset("bad", "bad")
		fr.db.set_single_value.assert_not_called()


class LangfuseEndpointDetectionTests(unittest.TestCase):
	def test_detects_langfuse_paths(self):
		self.assertTrue(ox.is_langfuse_endpoint("https://cloud.langfuse.com/api/public/otel/v1/traces"))
		self.assertTrue(ox.is_langfuse_endpoint("https://cloud.langfuse.com/api/public/otel/"))

	def test_other_endpoints_not_detected(self):
		self.assertFalse(ox.is_langfuse_endpoint("https://tempo.example.com:4318/v1/traces"))
		self.assertFalse(ox.is_langfuse_endpoint(""))
		self.assertFalse(ox.is_langfuse_endpoint(None))


class LangfuseAttributeTests(unittest.TestCase):
	def test_observation_type_per_operation(self):
		expected = {
			"chat": "generation",
			"invoke_agent": "agent",
			"execute_tool": "tool",
			"retrieval": "retriever",
		}
		for operation, kind in expected.items():
			attrs = ox.langfuse_attributes({"gen_ai.operation.name": operation})
			self.assertEqual(attrs["langfuse.observation.type"], kind)

	def test_unknown_operation_falls_back_to_span(self):
		self.assertEqual(ox.langfuse_attributes({})["langfuse.observation.type"], "span")

	def test_session_prefers_flow_run_then_agent_run(self):
		self.assertEqual(
			ox.langfuse_attributes({"huf.flow_run": "F1", "huf.agent_run": "A1"})["langfuse.session.id"], "F1"
		)
		self.assertEqual(ox.langfuse_attributes({"huf.agent_run": "A1"})["langfuse.session.id"], "A1")
		self.assertNotIn("langfuse.session.id", ox.langfuse_attributes({}))

	def test_hints_are_not_added_by_default(self):
		row = {
			"kind": "llm_call",
			"span_name": "openai/gpt-4o",
			"trace_id": "a" * 32,
			"span_id": "b" * 16,
			"attrs": {"model": "openai/gpt-4o"},
		}
		self.assertNotIn("langfuse.observation.type", ox.map_attributes(row, False))
		self.assertEqual(ox._span_attributes(row, False, True)["langfuse.observation.type"], "generation")
		self.assertNotIn("langfuse.observation.type", ox._span_attributes(row, False, False))

	def test_langfuse_hints_do_not_leak_content_when_capture_off(self):
		row = {
			"kind": "llm_call",
			"trace_id": "a" * 32,
			"span_id": "b" * 16,
			"attrs": {"model": "openai/gpt-4o", "prompt": "secret prompt text"},
		}
		attrs = ox._span_attributes(row, False, True)
		self.assertFalse(any("secret prompt text" in str(v) for v in attrs.values()))
