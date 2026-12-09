"""Security hardening for Knowledge endpoints (lane L10): permissions, input parsing, caps, secret masking."""

import json
import time
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import retriever
from huf.ai.knowledge.api import connection, preview
from huf.ai.knowledge.insights import overview
from huf.ai.knowledge.ingestion import direct
from huf.ai.knowledge.api.safe_input import MAX_QUERY_CHARS, MAX_TOP_K, run_with_deadline
from huf.ai.knowledge.api.secret_mask import PLACEHOLDER, mask_config, merge_placeholders
from huf.huf.doctype.knowledge_source import knowledge_source as ks_module

ON_BENCH = bool(getattr(frappe, "db", None))


def _user(email, role):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
	return email


class TestSecretMask(unittest.TestCase):
	def test_masks_secret_keys_only(self):
		cfg = {"pinecone_api_key": "pk", "weaviate_api_key": "wk", "redis_password": "rp", "pinecone_index_name": "idx", "hnsw_m": 16}
		out = mask_config(json.dumps(cfg))
		data = json.loads(out)
		self.assertEqual(data["pinecone_api_key"], PLACEHOLDER)
		self.assertEqual(data["weaviate_api_key"], PLACEHOLDER)
		self.assertEqual(data["redis_password"], PLACEHOLDER)
		self.assertEqual(data["pinecone_index_name"], "idx")
		self.assertEqual(data["hnsw_m"], 16)
		self.assertNotIn("pk", out.replace("pinecone", ""))

	def test_empty_secret_stays_empty_and_url_password_masked(self):
		data = json.loads(mask_config(json.dumps({"redis_password": "", "redis_url": "redis://u:hunter2@h:6379/0"})))
		self.assertEqual(data["redis_password"], "")
		self.assertNotIn("hunter2", data["redis_url"])

	def test_round_trip_keeps_replaces_and_drops(self):
		stored = json.dumps({"pinecone_api_key": "real", "hnsw_m": 16})
		# placeholder keeps the stored secret
		kept = json.loads(merge_placeholders(json.dumps({"pinecone_api_key": PLACEHOLDER, "hnsw_m": 32}), stored))
		self.assertEqual(kept, {"pinecone_api_key": "real", "hnsw_m": 32})
		# a new value replaces it
		new = json.loads(merge_placeholders(json.dumps({"pinecone_api_key": "other"}), stored))
		self.assertEqual(new["pinecone_api_key"], "other")
		# no stored secret: the placeholder must not become the secret
		self.assertNotIn("pinecone_api_key", json.loads(merge_placeholders(json.dumps({"pinecone_api_key": PLACEHOLDER}), None)))
		# URL with masked password
		url = json.loads(
			merge_placeholders(
				json.dumps({"redis_url": f"redis://u:{PLACEHOLDER}@h:6379"}), json.dumps({"redis_url": "redis://u:s3@h:6379"})
			)
		)
		self.assertEqual(url["redis_url"], "redis://u:s3@h:6379")

	def test_unparseable_text_with_secret_words_is_blanked(self):
		self.assertEqual(mask_config("{pinecone_api_key: real"), "{}")


class TestParsingAndCaps(unittest.TestCase):
	def _search(self, **kw):
		with patch.object(retriever, "_knowledge_search", return_value=[]) as inner, patch.object(
			frappe, "has_permission", return_value=True
		):
			retriever.knowledge_search(**{"query": "q", "knowledge_source": "S", **kw})
		return inner

	def test_non_json_arguments_are_validation_errors_not_500(self):
		for kw in ({"knowledge_sources": "not json"}, {"filters": "not json"}, {"filters": "[1]"}, {"top_k": "abc"}):
			with self.assertRaises(frappe.ValidationError, msg=str(kw)):
				self._search(**kw)

	def test_query_and_top_k_are_capped(self):
		inner = self._search(query="x" * 5_000_000, top_k=10**9)
		self.assertEqual(len(inner.call_args.args[0]), MAX_QUERY_CHARS)
		self.assertEqual(inner.call_args.kwargs["top_k"], MAX_TOP_K)

	def test_oversized_filters_are_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._search(filters=json.dumps({f"k{i}": 1 for i in range(500)}))

	def test_retry_inputs_bad_json_is_validation_error(self):
		with patch.object(frappe, "has_permission", return_value=True):
			for bad in ("not json", '{"a":1}', "[1, 2]"):
				with self.assertRaises(frappe.ValidationError, msg=bad):
					overview.retry_failed_inputs(inputs=bad)

	def test_preview_chunk_settings_bad_input(self):
		for kw in ({"chunk_size": "abc"}, {"chunk_overlap": "x"}):
			with self.assertRaises(frappe.ValidationError):
				preview.clamp_settings(kw.get("chunk_size"), kw.get("chunk_overlap"))
		with patch.object(frappe, "has_permission", return_value=True), self.assertRaises(frappe.ValidationError):
			preview.preview_chunks("S", text="hello", use_ocr="maybe")

	def test_connection_values_bad_json_and_types(self):
		with patch.object(frappe, "has_permission", return_value=True), patch.object(
			connection, "host_allowed", return_value=True
		):
			with self.assertRaises(frappe.ValidationError):
				connection.test_connection("not json")
			for bad in (123, ["h"]):
				with self.assertRaises(frappe.ValidationError):
					connection.test_connection({"knowledge_type": "chroma", "chroma_mode": "Server", "chroma_host": bad})
			with self.assertRaises(frappe.ValidationError):
				connection.test_connection(
					{"knowledge_type": "weaviate", "advanced_config": {"weaviate_host": 5}}
				)
			with self.assertRaises(frappe.ValidationError):
				connection.test_connection(
					{"knowledge_type": "pgvector", "pgvector_host": "db.example.com", "chunk_size": "abc"}
				)

	def test_probe_deadline_returns_instead_of_hanging(self):
		started = time.monotonic()
		with self.assertRaises(TimeoutError):
			run_with_deadline(lambda: time.sleep(3), seconds=0.2)
		self.assertLess(time.monotonic() - started, 1.5)

	def test_connection_probe_that_hangs_gets_a_plain_message(self):
		backend = MagicMock()
		backend.return_value.initialize.side_effect = lambda *a: time.sleep(3)
		with (
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(connection, "get_backend", return_value=backend),
			patch.object(connection, "host_allowed", return_value=True),
			patch.object(connection, "_readonly_probe", return_value=None),  # the pgvector read-only probe would hit the network
			patch.object(connection, "run_with_deadline", lambda fn: run_with_deadline(fn, seconds=0.2)),
		):
			out = connection.test_connection(
				{"knowledge_type": "pgvector", "pgvector_host": "db.example.com", "pgvector_user": "u"}
			)
		self.assertFalse(out["ok"])
		self.assertEqual(out["message"], connection.TIMED_OUT)


class TestWhitelistMethods(unittest.TestCase):
	def test_state_changing_endpoints_are_post_only(self):
		for fn in (ks_module.rebuild_index, ks_module.test_connection):
			self.assertEqual(tuple(frappe.allowed_http_methods_for_whitelisted_func[fn]), ("POST",), fn.__name__)


@unittest.skipUnless(ON_BENCH, "needs a bench")
class TestOnBench(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.reader = _user("l10-reader@example.com", "Huf User")
		cls.manager = _user("l10-manager@example.com", "Huf Manager")
		name = "L10 Secret Source"
		frappe.db.delete("Knowledge Source", {"name": name})
		doc = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": name,
				"knowledge_type": "sqlite_fts",
				"advanced_config": json.dumps({"pinecone_api_key": "SUPERSECRET", "hnsw_m": 16}),
			}
		).insert(ignore_permissions=True)
		cls.name = doc.name
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.db.delete("Knowledge Source", {"name": cls.name})
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_get_doc_as_dict_masks_for_everyone(self):
		for user in ("Administrator", self.manager):
			frappe.set_user(user)
			d = frappe.get_doc("Knowledge Source", self.name).as_dict()
			self.assertNotIn("SUPERSECRET", json.dumps(d, default=str))
			self.assertEqual(json.loads(d["advanced_config"])["pinecone_api_key"], PLACEHOLDER)

	def test_internal_attribute_stays_plaintext(self):
		# The column is masked now; backends get the real value from the encrypted store.
		from huf.huf.doctype.knowledge_source.advanced_secrets import full_advanced_config

		doc = frappe.get_doc("Knowledge Source", self.name)
		self.assertNotIn("SUPERSECRET", doc.advanced_config)
		self.assertIn("SUPERSECRET", full_advanced_config(doc))

	def test_read_only_user_cannot_read_field_via_client_paths(self):
		frappe.set_user(self.reader)
		from frappe.desk.form.load import getdoc
		from frappe.client import get as client_get

		self.assertNotIn("SUPERSECRET", json.dumps(client_get("Knowledge Source", self.name), default=str))
		getdoc("Knowledge Source", self.name)
		self.assertNotIn("SUPERSECRET", json.dumps(frappe.response.get("docs"), default=str))

	def test_doctype_json_hides_advanced_config_behind_permlevel(self):
		# get_list/get_value strip permlevel-1 fields for roles without permlevel-1 read. The bench site's
		# DocType row only changes on migrate, so the shipped definition is asserted here.
		import os

		path = os.path.join(os.path.dirname(ks_module.__file__), "knowledge_source.json")
		with open(path) as fh:
			meta = json.load(fh)
		field = next(f for f in meta["fields"] if f["fieldname"] == "advanced_config")
		self.assertEqual(field.get("permlevel"), 1)
		level1 = {p["role"] for p in meta["permissions"] if p.get("permlevel") == 1 and p.get("read")}
		self.assertEqual(level1, {"System Manager", "Huf Manager", "Huf Admin"})

	def test_save_round_trip_on_real_doc(self):
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Knowledge Source", self.name)
		payload = doc.as_dict()  # masked, as the form receives it
		payload["advanced_config"] = json.dumps({**json.loads(payload["advanced_config"]), "hnsw_m": 24})
		doc2 = frappe.get_doc("Knowledge Source", self.name)
		doc2.update(payload)
		doc2.save()
		from huf.huf.doctype.knowledge_source.advanced_secrets import full_advanced_config

		stored = json.loads(full_advanced_config(frappe.get_doc("Knowledge Source", self.name)))
		self.assertEqual(stored["pinecone_api_key"], "SUPERSECRET")
		self.assertEqual(stored["hnsw_m"], 24)
		doc3 = frappe.get_doc("Knowledge Source", self.name)
		doc3.advanced_config = json.dumps({"pinecone_api_key": "ROTATED"})
		doc3.save()
		self.assertEqual(
			json.loads(full_advanced_config(frappe.get_doc("Knowledge Source", self.name)))["pinecone_api_key"], "ROTATED"
		)

	def test_test_connection_and_rebuild_need_write_and_never_leak(self):
		frappe.set_user(self.reader)
		for fn in (ks_module.test_connection, ks_module.rebuild_index):
			with self.assertRaises(frappe.PermissionError):
				fn(self.name)

	def test_test_connection_hides_raw_exception(self):
		frappe.set_user("Administrator")
		frappe.db.set_value("Knowledge Source", self.name, "embedding_model", "openai/text-embedding-3-small")
		try:
			with patch(
				"huf.ai.knowledge.embedding.resolve_embedding_config",
				side_effect=Exception("postgresql://user:pw@10.0.0.5/db refused"),
			):
				out = ks_module.test_connection(self.name)
		finally:
			frappe.db.set_value("Knowledge Source", self.name, "embedding_model", None)
		text = json.dumps(out)
		self.assertNotIn("10.0.0.5", text)
		self.assertNotIn("pw@", text)

	def test_agent_has_permission_accepts_debug_and_user(self):
		agent = frappe.get_all("Agent", pluck="name", limit=1)
		if not agent:
			self.skipTest("no Agent on this site")
		doc = frappe.get_doc("Agent", agent[0])
		self.assertIsInstance(doc.has_permission("read", debug=True), bool)
		self.assertIsInstance(doc.has_permission("read", debug=False, user="Administrator"), bool)

	def test_resync_missing_and_forbidden_look_the_same(self):
		frappe.set_user(self.reader)
		with self.assertRaises(frappe.PermissionError) as missing:
			direct.resync_input("no-such-input-l10")
		inp = frappe.get_all("Knowledge Input", pluck="name", limit=1)
		if inp:
			with self.assertRaises(frappe.PermissionError) as forbidden:
				direct.resync_input(inp[0])
			self.assertEqual(str(missing.exception), str(forbidden.exception))
