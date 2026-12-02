"""Knowledge Source secrets (lane L22): list-style reads never carry them, and moving the server needs the key again."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.knowledge.api import connection
from huf.ai.knowledge.api.secret_mask import (
	CHANGE_SERVER_MESSAGE,
	PLACEHOLDER,
	join_secrets,
	server_change_keeps_secret,
	split_config,
)
from huf.ai.knowledge.indexer import _build_backend_config
from huf.huf.doctype.knowledge_source.advanced_secrets import full_advanced_config, load_secrets

ON_BENCH = bool(getattr(frappe, "db", None))
KEY = "FAKEPINECONE-KEY-L22"
PW_URL = "redis://u:FAKEPW-L22@cache.example.com:6379/0"
NAME = "L22 Secret Source"


class TestSplitJoin(unittest.TestCase):
	def test_split_then_join_round_trips(self):
		full = json.dumps({"pinecone_api_key": KEY, "redis_url": PW_URL, "hnsw_m": 16})
		masked, secrets = split_config(full)
		self.assertNotIn(KEY, masked)
		self.assertNotIn("FAKEPW-L22", masked)
		self.assertEqual(secrets, {"pinecone_api_key": KEY, "redis_url": PW_URL})
		self.assertEqual(json.loads(join_secrets(masked, secrets)), json.loads(full))

	def test_plain_config_has_nothing_to_hide(self):
		masked, secrets = split_config(json.dumps({"hnsw_m": 16}))
		self.assertEqual(secrets, {})
		self.assertEqual(json.loads(masked), {"hnsw_m": 16})

	def test_moved_server_with_kept_secret_is_flagged(self):
		old = json.dumps({"pinecone_host": "a.example.com", "pinecone_api_key": KEY})
		for new, expect in (
			({"pinecone_host": "evil.example.com", "pinecone_api_key": PLACEHOLDER}, True),
			({"pinecone_host": "evil.example.com", "pinecone_api_key": "NEWKEY"}, False),
			({"pinecone_host": "a.example.com", "pinecone_api_key": PLACEHOLDER}, False),
			({"pinecone_host": "evil.example.com"}, False),
		):
			self.assertEqual(server_change_keeps_secret(new, old), expect, new)

	def test_masked_url_password_is_not_a_server_move(self):
		old = json.dumps({"redis_url": PW_URL})
		same = {"redis_url": "redis://u:" + PLACEHOLDER + "@cache.example.com:6379/0"}
		other = {"redis_url": "redis://u:" + PLACEHOLDER + "@evil.example.com:6379/0"}
		self.assertFalse(server_change_keeps_secret(same, old))
		self.assertTrue(server_change_keeps_secret(other, old))


class TestFormDefaultsAreNotAServerMove(unittest.TestCase):
	def test_default_or_blank_host_filled_in_by_the_form_is_not_a_move(self):
		old = json.dumps({"pinecone_api_key": "sk-real"})
		blank = json.dumps({"pinecone_api_key": PLACEHOLDER, "pinecone_host": ""})
		self.assertFalse(server_change_keeps_secret(blank, old))
		old = json.dumps({"weaviate_api_key": "sk-real"})
		dflt = json.dumps({"weaviate_api_key": PLACEHOLDER, "weaviate_host": "localhost"})
		self.assertFalse(server_change_keeps_secret(dflt, old, {"weaviate_host": "localhost"}))
		self.assertTrue(server_change_keeps_secret(json.dumps({"weaviate_api_key": PLACEHOLDER, "weaviate_host": "evil.example"}), old, {"weaviate_host": "localhost"}))


class TestTypedProbeNeverSendsPlaceholder(unittest.TestCase):
	def test_placeholder_key_is_blanked_before_probe(self):
		seen = {}

		def probe(ktype, config):
			seen.update(config)
			return True, "Healthy"

		with (
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(connection, "host_allowed", return_value=True),
			patch.object(connection, "_readonly_probe", side_effect=probe),
		):
			connection.test_connection(
				{
					"knowledge_type": "pinecone",
					"advanced_config": {"pinecone_api_key": PLACEHOLDER, "pinecone_host": "x.example.com"},
				}
			)
		self.assertEqual(seen.get("pinecone_api_key"), "")


def _user(email, role):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0, "roles": [{"role": role}]}
		).insert(ignore_permissions=True)
		frappe.db.commit()
	return email


@unittest.skipUnless(ON_BENCH, "needs a bench")
class TestOnBench(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.manager = _user("l22-manager@example.com", "Huf Manager")
		cls.reader = _user("l22-reader@example.com", "Huf User")

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Knowledge Source", {"name": NAME})
		self.doc = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": NAME,
				"knowledge_type": "sqlite_fts",
				"advanced_config": json.dumps(
					{"pinecone_api_key": KEY, "pinecone_host": "a.example.com", "redis_url": PW_URL, "hnsw_m": 16}
				),
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.db.delete("Knowledge Source", {"name": NAME})
		frappe.db.commit()

	def _reload(self):
		return frappe.get_doc("Knowledge Source", NAME)

	def test_column_never_holds_the_secret(self):
		raw = frappe.db.get_value("Knowledge Source", NAME, "advanced_config")
		self.assertNotIn(KEY, raw)
		self.assertNotIn("FAKEPW-L22", raw)
		self.assertEqual(json.loads(raw)["pinecone_api_key"], PLACEHOLDER)
		self.assertEqual(json.loads(raw)["hnsw_m"], 16)

	def test_backends_still_get_the_real_values(self):
		doc = self._reload()
		self.assertEqual(load_secrets(NAME)["pinecone_api_key"], KEY)
		self.assertEqual(json.loads(full_advanced_config(doc))["pinecone_api_key"], KEY)
		self.assertEqual(_build_backend_config(doc)["pinecone_api_key"], KEY)

	def test_every_list_style_read_is_masked_for_manager_and_admin(self):
		from frappe.client import get_list as client_get_list
		from frappe.desk.reportview import execute as report_execute

		for user in ("Administrator", self.manager):
			frappe.set_user(user)
			reads = {
				"client.get_list *": client_get_list("Knowledge Source", fields=["*"], filters={"name": NAME}),
				"client.get_list field": client_get_list("Knowledge Source", fields=["name", "advanced_config"], filters={"name": NAME}),
				"get_list": frappe.get_list("Knowledge Source", fields=["advanced_config"], filters={"name": NAME}),
				"reportview": report_execute("Knowledge Source", fields=["`tabKnowledge Source`.`advanced_config`"], filters=[["name", "=", NAME]]),
				"get_value": frappe.client.get_value("Knowledge Source", "advanced_config", {"name": NAME}),
				"get_all": frappe.get_all("Knowledge Source", fields=["advanced_config"], filters={"name": NAME}),
			}
			for label, value in reads.items():
				text = json.dumps(value, default=str)
				self.assertNotIn(KEY, text, f"{user} {label}")
				self.assertNotIn("FAKEPW-L22", text, f"{user} {label}")
				self.assertIn(PLACEHOLDER, text, f"{user} {label}")

	def test_export_query_is_masked(self):
		from frappe.desk.reportview import export_query

		frappe.set_user(self.manager)
		frappe.form_dict.update(
			doctype="Knowledge Source", file_format_type="CSV", fields=json.dumps(["advanced_config"]),
			filters=json.dumps([["name", "=", NAME]]), title="x",
		)
		export_query()
		out = str(frappe.response.get("filecontent") or frappe.response.get("result"))
		self.assertIn(PLACEHOLDER, out)
		self.assertNotIn(KEY, out)

	def test_masked_round_trip_keeps_the_stored_secret(self):
		doc = self._reload()
		payload = doc.as_dict()
		payload["advanced_config"] = json.dumps({**json.loads(payload["advanced_config"]), "hnsw_m": 24})
		doc2 = self._reload()
		doc2.update(payload)
		doc2.save()
		after = json.loads(full_advanced_config(self._reload()))
		self.assertEqual(after["pinecone_api_key"], KEY)
		self.assertEqual(after["hnsw_m"], 24)
		self.assertNotIn(KEY, frappe.db.get_value("Knowledge Source", NAME, "advanced_config"))

	def test_rotating_the_key_replaces_it(self):
		doc = self._reload()
		cfg = json.loads(doc.advanced_config)
		cfg["pinecone_api_key"] = "ROTATED-L22"
		doc.advanced_config = json.dumps(cfg)
		doc.save()
		self.assertEqual(json.loads(full_advanced_config(self._reload()))["pinecone_api_key"], "ROTATED-L22")

	def _save_with(self, **changes):
		doc = self._reload()
		cfg = json.loads(doc.advanced_config)
		cfg.update(changes)
		doc.advanced_config = json.dumps(cfg)
		doc.save()

	def test_changing_the_server_without_the_key_is_rejected(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._save_with(pinecone_host="evil.example.com")
		self.assertIn(CHANGE_SERVER_MESSAGE, str(ctx.exception))
		self.assertEqual(json.loads(full_advanced_config(self._reload()))["pinecone_host"], "a.example.com")

	def test_changing_the_server_in_the_url_without_the_password_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._save_with(redis_url="redis://u:" + PLACEHOLDER + "@evil.example.com:6379/0")

	def test_changing_the_server_with_the_key_retyped_is_accepted(self):
		self._save_with(pinecone_host="b.example.com", pinecone_api_key="RETYPED-L22", redis_url="redis://u:pw2@b.example.com/0")
		after = json.loads(full_advanced_config(self._reload()))
		self.assertEqual(after["pinecone_host"], "b.example.com")
		self.assertEqual(after["pinecone_api_key"], "RETYPED-L22")

	def test_saving_with_the_server_unchanged_is_accepted(self):
		self._save_with(hnsw_m=32)
		self.assertEqual(json.loads(full_advanced_config(self._reload()))["pinecone_api_key"], KEY)

	def test_pgvector_host_move_needs_the_password_again(self):
		frappe.db.set_value("Knowledge Source", NAME, "pgvector_host", "db-a.example.com")
		doc = self._reload()
		doc.pgvector_host = "evil.example.com"
		doc.pgvector_password = "*****"  # noqa: S105
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_manager_edit_through_the_form_field_stays_hidden_in_lists(self):
		frappe.set_user(self.manager)
		doc = self._reload()
		doc.advanced_config = json.dumps({"pinecone_api_key": "SNEAK"})
		doc.save()
		self.assertEqual(json.loads(full_advanced_config(self._reload()))["pinecone_api_key"], "SNEAK")
		self.assertNotIn("SNEAK", json.dumps(frappe.get_list("Knowledge Source", fields=["advanced_config"], filters={"name": NAME}), default=str))


@unittest.skipUnless(ON_BENCH, "needs a bench")
class TestLegacyRowPatch(unittest.TestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.db.delete("Knowledge Source", {"name": NAME})
		frappe.db.commit()

	def test_patch_moves_a_plaintext_row_and_is_repeatable(self):
		from huf.patches.v1.knowledge_source_move_secrets import execute

		frappe.db.delete("Knowledge Source", {"name": NAME})
		frappe.get_doc({"doctype": "Knowledge Source", "source_name": NAME, "knowledge_type": "sqlite_fts"}).insert(
			ignore_permissions=True
		)
		# A row written before this change: the real key sits in the column.
		frappe.db.set_value("Knowledge Source", NAME, "advanced_config", json.dumps({"pinecone_api_key": KEY, "hnsw_m": 8}))
		execute()
		execute()
		raw = frappe.db.get_value("Knowledge Source", NAME, "advanced_config")
		self.assertNotIn(KEY, raw)
		self.assertEqual(load_secrets(NAME), {"pinecone_api_key": KEY})
		self.assertEqual(json.loads(full_advanced_config(frappe.get_doc("Knowledge Source", NAME)))["pinecone_api_key"], KEY)
