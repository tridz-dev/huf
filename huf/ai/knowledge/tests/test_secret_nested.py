"""Nested Knowledge Source secrets are masked, restored, and scrubbed from old Error Log rows."""

import json
import unittest

import frappe

from huf.ai.knowledge.api.secret_mask import PLACEHOLDER, join_secrets, merge_placeholders, split_config
from huf.ai.knowledge.api.secret_scrub import scrub_text, secret_values

ON_BENCH = bool(getattr(frappe, "db", None))
NESTED_KEY = "FAKE-NESTED-KEY-L22B"
LIST_PW = "FAKE-LIST-PW-L22B"
NAME = "L22B Nested Source"
CFG = {
	"hnsw_m": 8,
	"auth": {"api_key": NESTED_KEY, "region": "eu", "deep": {"token": "FAKE-DEEP-TOK-L22B"}},
	"replicas": [{"host": "r1", "password": LIST_PW}, {"host": "r2"}],
}


class TestNested(unittest.TestCase):
	def test_split_masks_nested_and_round_trips(self):
		masked, secrets = split_config(json.dumps(CFG))
		self.assertNotIn(NESTED_KEY, masked)
		self.assertNotIn(LIST_PW, masked)
		self.assertNotIn("FAKE-DEEP-TOK-L22B", masked)
		self.assertEqual(json.loads(masked)["auth"]["region"], "eu")
		self.assertEqual(json.loads(masked)["auth"]["api_key"], PLACEHOLDER)
		self.assertEqual(json.loads(join_secrets(masked, secrets)), CFG)

	def test_placeholder_save_keeps_nested_secret(self):
		masked, _ = split_config(json.dumps(CFG))
		restored = merge_placeholders(masked, json.dumps(CFG))
		self.assertEqual(json.loads(restored), CFG)

	def test_placeholder_without_stored_value_is_dropped(self):
		out = json.loads(merge_placeholders(json.dumps({"auth": {"api_key": PLACEHOLDER, "region": "x"}}), "{}"))
		self.assertEqual(out, {"auth": {"region": "x"}})

	def test_scrub_text_is_idempotent(self):
		values = secret_values(split_config(json.dumps(CFG))[1], "{}")
		text = f"Knowledge Source failed: {NESTED_KEY} and {LIST_PW}"
		once = scrub_text(text, values)
		self.assertNotIn(NESTED_KEY, once)
		self.assertNotIn(LIST_PW, once)
		self.assertEqual(scrub_text(once, values), once)


@unittest.skipUnless(ON_BENCH, "needs a bench")
class TestPatches(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Knowledge Source", {"name": NAME})
		frappe.get_doc({"doctype": "Knowledge Source", "source_name": NAME, "knowledge_type": "sqlite_fts"}).insert(
			ignore_permissions=True
		)
		self.log = frappe.get_doc(
			{"doctype": "Error Log", "method": "Knowledge Source index", "error": f"Knowledge Source boom {NESTED_KEY}"}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()

	def test_move_patch_handles_nested_and_leaves_invalid_json(self):
		from huf.huf.doctype.knowledge_source.advanced_secrets import load_secrets
		from huf.patches.v1.knowledge_source_move_secrets import execute

		frappe.db.set_value("Knowledge Source", NAME, "advanced_config", json.dumps(CFG))
		execute()
		execute()
		raw = frappe.db.get_value("Knowledge Source", NAME, "advanced_config")
		self.assertNotIn(NESTED_KEY, raw)
		self.assertEqual(load_secrets(NAME)["auth"]["api_key"], NESTED_KEY)
		bad = '{"api_key": "FAKE-BAD-JSON-L22B", '
		frappe.db.set_value("Knowledge Source", NAME, "advanced_config", bad)
		execute()
		self.assertEqual(frappe.db.get_value("Knowledge Source", NAME, "advanced_config"), bad)

	def test_error_log_scrub_patch(self):
		from huf.patches.v1.knowledge_source_move_secrets import execute as move
		from huf.patches.v1.knowledge_source_scrub_error_log import execute

		other = frappe.get_doc(
			{"doctype": "Error Log", "method": "Knowledge Source sync", "error": f"boom {NESTED_KEY}"}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Knowledge Source", NAME, "advanced_config", json.dumps(CFG))
		move()
		execute()
		execute()
		error = frappe.db.get_value("Error Log", self.log.name, "error")
		self.assertNotIn(NESTED_KEY, error)
		self.assertIn(PLACEHOLDER, error)
		self.assertNotIn(NESTED_KEY, frappe.db.get_value("Error Log", other.name, "error"))
