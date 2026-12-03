"""Model proxy request rules, redaction and stream assembly (no site needed)."""

import json
import unittest

from huf.ai.runtime.dispatcher import model_request as mr
from huf.ai.runtime.dispatcher.core import ProtocolError


def parse(raw, max_bytes=10_000, max_messages=5, max_out=100):
	return mr.parse_request(raw, max_bytes, max_messages, max_out)


MSG = [{"role": "user", "content": "hi"}]


class TestParseRequest(unittest.TestCase):
	def test_ok_json_string_and_clamp(self):
		out = parse(json.dumps({"messages": MSG, "params": {"max_tokens": 5000, "temperature": 0.2}}))
		self.assertEqual(out["params"], {"max_tokens": 100, "temperature": 0.2})
		self.assertIsNone(out["model"])
		self.assertIsNone(out["tools"])

	def test_rejects_endpoint_and_key_overrides(self):
		for bad in ("api_key", "api_base", "base_url", "extra_headers", "custom_llm_provider", "callbacks"):
			with self.assertRaises(ProtocolError):
				parse({"messages": MSG, "params": {bad: "x"}})
		with self.assertRaises(ProtocolError):
			parse({"messages": MSG, "api_key": "x"})

	def test_size_and_shape_limits(self):
		with self.assertRaises(ProtocolError):
			parse({"messages": [{"role": "user", "content": "x" * 20_000}]})
		with self.assertRaises(ProtocolError):
			parse({"messages": MSG * 6})
		for bad in (
			{"messages": []},
			{"messages": [{"role": "root"}]},
			"not json",
			[1],
			{"messages": MSG, "model": ""},
		):
			with self.assertRaises(ProtocolError):
				parse(bad)
		with self.assertRaises(ProtocolError):
			parse({"messages": MSG, "tools": [{"type": "code"}]})
		with self.assertRaises(ProtocolError):
			parse({"messages": MSG, "params": {"max_tokens": -1}})


class TestRedact(unittest.TestCase):
	def test_known_secret_and_key_shapes(self):
		secret = "zz-plain-secret-value"
		text = (
			f"bad key {secret} and sk-abcdefghijklmnop1234 Bearer abc.def.ghijklmnop api_key=hunter22hunter"
		)
		out = mr.redact(text, [secret])
		for leaked in (secret, "sk-abcdefghijklmnop1234", "abc.def.ghijklmnop", "hunter22hunter"):
			self.assertNotIn(leaked, out)
		self.assertIn(mr.REDACTED, out)


class TestAssembly(unittest.TestCase):
	def test_message_from_response_drops_extras(self):
		resp = {
			"choices": [
				{
					"finish_reason": "tool_calls",
					"message": {
						"content": None,
						"tool_calls": [{"id": "c1", "function": {"name": "f", "arguments": "{}"}}],
						"provider_specific_fields": {"x": 1},
					},
				}
			],
			"_hidden_params": {"api_key": "nope"},
		}
		msg, finish = mr.message_from_response(resp)
		self.assertEqual(finish, "tool_calls")
		self.assertEqual(msg["tool_calls"][0]["function"]["name"], "f")
		self.assertNotIn("nope", json.dumps(msg))

	def test_stream_assembler(self):
		acc = mr.StreamAssembler()
		chunks = [
			{"choices": [{"delta": {"content": "Hel"}}]},
			{"choices": [{"delta": {"content": "lo"}}]},
			{
				"choices": [
					{
						"delta": {
							"tool_calls": [
								{"index": 0, "id": "t1", "function": {"name": "f", "arguments": '{"a"'}}
							]
						}
					}
				]
			},
			{
				"choices": [
					{
						"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ":1}"}}]},
						"finish_reason": "stop",
					}
				]
			},
			{"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}},
		]
		events = [acc.add(c) for c in chunks]
		self.assertEqual(events[0], {"type": "delta", "content": "Hel"})
		self.assertIsNone(events[-1])
		msg = acc.message()
		self.assertEqual(msg["content"], "Hello")
		self.assertEqual(msg["tool_calls"][0]["function"], {"name": "f", "arguments": '{"a":1}'})
		self.assertEqual(acc.finish_reason, "stop")
		self.assertEqual(acc.usage["prompt_tokens"], 3)
