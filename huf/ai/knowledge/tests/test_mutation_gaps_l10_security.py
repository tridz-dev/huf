"""Mutation-audit gap tests for lane L10-SECURITY (safe_input, secret_mask), Track-Item: AUDIT-MUT-2.

Limits are asserted as literals: the lane tests import the constants they check, so changing a
constant could never fail them.
"""

import contextvars
import inspect
import json
import time
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import retriever
from huf.ai.knowledge.api import connection, safe_input
from huf.ai.knowledge.api.safe_input import (
	cap_query,
	check_filters,
	parse_int_arg,
	parse_json_arg,
	run_with_deadline,
)
from huf.ai.knowledge.api.secret_mask import mask_config, merge_placeholders
from huf.huf.doctype.knowledge_source import knowledge_source as ks_module


class TestLimitsAreExact(unittest.TestCase):
	def test_constants(self):
		self.assertEqual(
			(safe_input.MAX_QUERY_CHARS, safe_input.MAX_FILTER_KEYS, safe_input.MAX_JSON_ARG_CHARS),
			(2000, 50, 20000),
		)
		self.assertEqual(safe_input.PROBE_TIMEOUT_SECONDS, 8)
		self.assertEqual(inspect.signature(run_with_deadline).parameters["seconds"].default, 8)

	def test_query_cut_at_2000(self):
		self.assertEqual(len(cap_query("a" * 2001)), 2000)
		self.assertEqual(len(cap_query("a" * 2000)), 2000)
		self.assertEqual(cap_query("short"), "short")

	def test_query_must_be_text(self):
		for bad in (123, None, ["a"], {"q": 1}):
			with self.assertRaises(frappe.ValidationError):
				cap_query(bad)

	def test_filters_accept_50_keys_reject_51(self):
		self.assertEqual(len(check_filters({f"k{i}": 1 for i in range(50)})), 50)
		with self.assertRaises(frappe.ValidationError):
			check_filters({f"k{i}": 1 for i in range(51)})

	def test_json_arg_size_boundary(self):
		ok = "[" + '"' + "a" * (20000 - 4) + '"' + "]"
		self.assertEqual(len(ok), 20000)
		self.assertEqual(len(parse_json_arg(ok, "x", kind=list)), 1)
		with self.assertRaises(frappe.ValidationError):
			parse_json_arg(ok[:-1] + " ]", "x", kind=list)  # 20001 chars


class TestParseJsonArg(unittest.TestCase):
	def test_empty_string_and_none_use_default(self):
		self.assertEqual(parse_json_arg("", "x", default={"d": 1}), {"d": 1})
		self.assertEqual(parse_json_arg(None, "x", default=[2]), [2])

	def test_oversized_text_is_rejected_before_parsing(self):
		with self.assertRaises(frappe.ValidationError):
			parse_json_arg("[" + "1," * 11000 + "1]", "x", kind=list)


class TestParseIntArg(unittest.TestCase):
	def test_empty_uses_default(self):
		self.assertEqual(parse_int_arg("", "n", 5), 5)
		self.assertEqual(parse_int_arg(None, "n", 7), 7)

	def test_bool_is_not_a_number(self):
		for bad in (True, False):
			with self.assertRaises(frappe.ValidationError):
				parse_int_arg(bad, "n")

	def test_float_text_truncates(self):
		self.assertEqual(parse_int_arg("12.7", "n"), 12)
		self.assertEqual(parse_int_arg(3.9, "n"), 3)

	def test_garbage_and_overflow_are_validation_errors(self):
		for bad in ("abc", "1e999", "inf", "nan", [1], {}):
			with self.assertRaises(frappe.ValidationError, msg=repr(bad)):
				parse_int_arg(bad, "n")

	def test_clamps_both_ends(self):
		self.assertEqual(parse_int_arg(0, "n", None, 1, 10), 1)
		self.assertEqual(parse_int_arg(-5, "n", None, 1, 10), 1)
		self.assertEqual(parse_int_arg(99, "n", None, 1, 10), 10)
		self.assertEqual(parse_int_arg(5, "n", None, 1, 10), 5)
		self.assertEqual(parse_int_arg(5, "n"), 5)


class TestRunWithDeadline(unittest.TestCase):
	def test_timeout_message_is_the_friendly_one(self):
		with self.assertRaisesRegex(TimeoutError, "connection timed out"):
			run_with_deadline(lambda: time.sleep(0.5), seconds=0.05)

	def test_caller_context_is_visible_in_the_worker_thread(self):
		var = contextvars.ContextVar("probe_var", default="unset")
		var.set("from-caller")
		self.assertEqual(run_with_deadline(var.get), "from-caller")

	def test_returns_value(self):
		self.assertEqual(run_with_deadline(lambda: 42), 42)


class TestSecretMaskContract(unittest.TestCase):
	def test_placeholder_literal_matches_frontend_constant(self):
		from huf.ai.knowledge.api.secret_mask import PLACEHOLDER

		self.assertEqual(PLACEHOLDER, "********")

	def test_each_secret_key_family_is_masked_case_insensitively(self):
		for key in (
			"auth_token",
			"access_token",
			"basic_auth",
			"client_secret",
			"API_KEY",
			"Password",
			"private_key",
		):
			out = mask_config({key: "s3cret"})
			self.assertEqual(out, {key: "********"}, key)

	def test_dict_in_dict_out_and_str_in_str_out(self):
		self.assertIsInstance(mask_config({"a_token": "x"}), dict)
		self.assertIsInstance(mask_config('{"a_token": "x"}'), str)

	def test_non_object_json_and_empty_are_passed_through(self):
		for text in ("[1, 2]", "42", "", "   ", None):
			self.assertEqual(mask_config(text), text)

	def test_merge_unparseable_new_text_is_returned_as_is(self):
		self.assertEqual(merge_placeholders("not json", '{"a_token": "x"}'), "not json")

	def test_merge_keeps_dict_type_and_drops_empty_stored(self):
		out = merge_placeholders({"a_token": "********", "n": 1}, {"a_token": "", "n": 0})
		self.assertEqual(out, {"n": 1})
		kept = merge_placeholders({"a_token": "********"}, {"a_token": "real"})
		self.assertEqual(kept, {"a_token": "real"})

	def test_merge_stringifies_non_string_stored_secret(self):
		self.assertEqual(
			merge_placeholders({"a_token": "********"}, {"a_token": 12345}), {"a_token": "12345"}
		)

	def test_merge_json_text_round_trip(self):
		out = merge_placeholders(json.dumps({"a_token": "********"}), json.dumps({"a_token": "real"}))
		self.assertEqual(json.loads(out), {"a_token": "real"})


class TestKnowledgeSearchInputTypes(unittest.TestCase):
	def _search(self, **kw):
		with (
			patch.object(retriever.frappe, "has_permission", return_value=True),
			patch.object(retriever, "_knowledge_search", return_value=[]) as inner,
		):
			retriever.knowledge_search("q", **kw)
		return inner

	def test_source_names_must_be_text(self):
		for kw in (
			{"knowledge_sources": ["ok", {"x": 1}]},
			{"knowledge_sources": [1, 2]},
			{"knowledge_source": {"a": 1}},
		):
			# Rejected either by Frappe's own type check (a TypeError) or by our input parsing (a ValidationError).
			with self.assertRaises((frappe.ValidationError, TypeError), msg=repr(kw)):
				self._search(**kw)

	def test_valid_names_pass_through(self):
		inner = self._search(knowledge_sources='["A", "B"]')
		self.assertEqual(inner.call_args.kwargs["knowledge_sources"], ["A", "B"])
		self.assertIsNone(inner.call_args.kwargs["agent"])
		self.assertIs(inner.call_args.kwargs["ignore_permissions"], False)


class TestConnectionProbeInput(unittest.TestCase):
	def _call(self, values):
		with patch.object(connection.frappe, "has_permission", return_value=True):
			return connection.test_connection(values)

	def test_knowledge_type_must_be_text(self):
		for bad in ({"a": 1}, ["pgvector"], 5):
			with self.assertRaises(frappe.ValidationError, msg=repr(bad)):
				self._call({"knowledge_type": bad})

	def test_advanced_config_must_be_json_object(self):
		for bad in ("{not json", "[1, 2]", "42"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				self._call({"knowledge_type": "pgvector", "advanced_config": bad})


class TestKnowledgeSourceEndpoints(unittest.TestCase):
	def _doc(self, **attrs):
		doc = MagicMock()
		doc.knowledge_type = attrs.get("knowledge_type", "pgvector")
		doc.embedding_model = attrs.get("embedding_model", "emb-1")
		return doc

	def test_rebuild_index_needs_write_permission(self):
		doc = self._doc()
		doc.check_permission.side_effect = frappe.PermissionError
		with (
			patch.object(ks_module.frappe, "get_doc", return_value=doc),
			patch.object(ks_module.frappe, "enqueue") as enq,
		):
			with self.assertRaises(frappe.PermissionError):
				ks_module.rebuild_index("SRC")
		doc.check_permission.assert_called_once_with("write")
		doc.save.assert_not_called()
		enq.assert_not_called()

	def test_connection_test_needs_write_permission_before_any_probe(self):
		doc = self._doc()
		doc.check_permission.side_effect = frappe.PermissionError
		with (
			patch.object(ks_module.frappe, "get_doc", return_value=doc),
			patch("huf.ai.knowledge.embedding.get_embedding") as emb,
		):
			with self.assertRaises(frappe.PermissionError):
				ks_module.test_connection("SRC")
		doc.check_permission.assert_called_once_with("write")
		emb.assert_not_called()

	def test_failures_are_summarised_never_raw(self):
		doc = self._doc()
		raw = "could not connect to db.internal.corp:5432 password=hunter2 sk-LEAK123"
		with (
			patch.object(ks_module.frappe, "get_doc", return_value=doc),
			patch.object(ks_module.frappe, "log_error") as log,
			patch("huf.ai.knowledge.backends.pgvector_backend.PGVectorBackend", side_effect=Exception(raw)),
			patch("huf.ai.knowledge.indexer._build_backend_config", return_value={}),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=Exception(raw)),
		):
			out = ks_module.test_connection("SRC")
		self.assertFalse(out["success"])
		for part in ("pgvector", "embedding"):
			self.assertEqual(out["results"][part]["status"], "error")
		blob = json.dumps(out)
		for secret in ("hunter2", "LEAK123", "internal.corp"):
			self.assertNotIn(secret, blob)
		self.assertGreaterEqual(log.call_count, 2)  # the raw error goes to the log instead

	def test_success_reports_chunk_count_and_dimension(self):
		doc = self._doc()
		backend = MagicMock()
		backend.get_stats.return_value = {"chunk_count": 5}
		with (
			patch.object(ks_module.frappe, "get_doc", return_value=doc),
			patch("huf.ai.knowledge.backends.pgvector_backend.PGVectorBackend", return_value=backend),
			patch("huf.ai.knowledge.indexer._build_backend_config", return_value={"c": 1}),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", return_value=[0.1, 0.2, 0.3]),
		):
			out = ks_module.test_connection("SRC")
		self.assertTrue(out["success"])
		self.assertEqual(out["results"]["pgvector"], {"status": "ok", "chunk_count": 5})
		self.assertEqual(out["results"]["embedding"], {"status": "ok", "dimension": 3})
		backend.initialize.assert_called_once_with("SRC", {"c": 1})

	def test_hanging_probe_is_cut_off_at_the_deadline(self):
		doc = self._doc(knowledge_type="sqlite_fts")
		real = safe_input.run_with_deadline
		started = time.monotonic()
		with (
			patch.object(ks_module.frappe, "get_doc", return_value=doc),
			patch.object(ks_module.frappe, "log_error"),
			patch("huf.ai.knowledge.api.safe_input.run_with_deadline", lambda fn: real(fn, 0.05)),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "m"}),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=lambda *a, **k: time.sleep(1.0)),
		):
			out = ks_module.test_connection("SRC")
		self.assertLess(time.monotonic() - started, 0.8)
		self.assertEqual(out["results"]["embedding"]["status"], "error")
		self.assertNotIn("pgvector", out["results"])


class TestAgentHasPermissionAcceptsFrappeKwargs(unittest.TestCase):
	def test_explicit_user_is_the_one_checked(self):
		from huf.huf.doctype.agent.agent import Agent

		with patch.object(frappe, "get_roles", return_value=["System Manager"]) as roles:
			self.assertTrue(
				Agent.has_permission(MagicMock(), "write", debug=True, user="someone@example.com")
			)
		roles.assert_called_once_with("someone@example.com")
