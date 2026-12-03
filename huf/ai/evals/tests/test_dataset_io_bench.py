"""Bench tests: DocTypes, permissions, import/export. Run with
bench --site <site> run-tests --module huf.ai.evals.tests.test_dataset_io_bench"""
import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import api, dataset_io

USER = "evals_tester@example.com"


def _set_flag(v):
	frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", v)


class TestEvalDatasetBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		_set_flag(1)
		self.ds = frappe.get_doc({"doctype": "Evaluation Dataset", "dataset_name": "t04-ds-" + frappe.generate_hash(length=6)}).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		_set_flag(0)
		frappe.db.rollback()

	def _csv(self, n, bad=()):
		lines = ["case_id,input_prompt,tags"]
		for i in range(n):
			lines.append(f"bad id {i},x," if i in bad else f"c{i},prompt {i},t")
		return "\n".join(lines) + "\n"

	def test_case_count_and_unique(self):
		c = frappe.get_doc({"doctype": "Evaluation Case", "dataset": self.ds.name, "case_id": "a", "input_prompt": "p"}).insert()
		self.assertEqual(frappe.db.get_value("Evaluation Dataset", self.ds.name, "case_count"), 1)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Evaluation Case", "dataset": self.ds.name, "case_id": "a", "input_prompt": "q"}).insert()
		c.delete()
		self.assertEqual(frappe.db.get_value("Evaluation Dataset", self.ds.name, "case_count"), 0)

	def test_invalid_json_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Evaluation Case", "dataset": self.ds.name, "case_id": "a",
				"input_prompt": "p", "expected_tool_calls_json": "{bad"}).insert()

	def test_import_1000_with_3_bad_rows_and_reimport_noop(self):
		content = self._csv(1000, bad={5, 500, 999})
		dry = api.import_dataset(self.ds.name, "csv", content=content, dry_run=1)
		self.assertEqual(len(dry["errors"]), 3)
		self.assertEqual(frappe.db.count("Evaluation Case", {"dataset": self.ds.name}), 0)
		rep = api.import_dataset(self.ds.name, "csv", content=content, dry_run=0)
		self.assertEqual((rep["created"], len(rep["errors"])), (997, 3))
		self.assertEqual(frappe.db.get_value("Evaluation Dataset", self.ds.name, "case_count"), 997)
		again = api.import_dataset(self.ds.name, "csv", content=content, dry_run=0)
		self.assertEqual((again["created"], again["updated"], again["unchanged"]), (0, 0, 997))

	def test_upsert_update_and_append_conflict(self):
		api.import_dataset(self.ds.name, "csv", content="case_id,input_prompt\na,one\n", dry_run=0)
		rep = api.import_dataset(self.ds.name, "csv", content="case_id,input_prompt\na,two\n", dry_run=0)
		self.assertEqual(rep["updated"], 1)
		rep = api.import_dataset(self.ds.name, "csv", content="case_id,input_prompt\na,three\n", mode="append", dry_run=0)
		self.assertEqual(len(rep["errors"]), 1)
		self.assertEqual(frappe.db.get_value("Evaluation Case", {"dataset": self.ds.name}, "input_prompt"), "two")

	def test_export_roundtrip(self):
		rows = [{"case_id": "a", "input_prompt": "=HYPERLINK(x)", "expected_tool_calls_json": [{"tool": "t", "args_match": {"k": 1}}],
			"max_cost_usd": 0.25, "tags": "x"}, {"case_id": "b", "input_prompt": "-1 plus"}]
		dataset_io.import_cases(self.ds.name, rows, dry_run=False)
		for fmt in ("csv", "json"):
			text = api.export_dataset(self.ds.name, fmt)
			if fmt == "csv":
				self.assertIn("'=HYPERLINK(x)", text)
			other = frappe.get_doc({"doctype": "Evaluation Dataset", "dataset_name": self.ds.name + fmt}).insert()
			api.import_dataset(other.name, fmt, content=text, dry_run=0)
			a = {r["case_id"]: dataset_io.normalize_case(r) for r in frappe.get_all("Evaluation Case", filters={"dataset": self.ds.name}, fields=list(dataset_io.CASE_FIELDS))}
			b = {r["case_id"]: dataset_io.normalize_case(r) for r in frappe.get_all("Evaluation Case", filters={"dataset": other.name}, fields=list(dataset_io.CASE_FIELDS))}
			a = {k: {**v, "origin": None} for k, v in a.items()}
			b = {k: {**v, "origin": None} for k, v in b.items()}
			self.assertEqual(a, b)

	def test_flag_off_blocks_api(self):
		_set_flag(0)
		with self.assertRaises(frappe.PermissionError):
			api.import_dataset(self.ds.name, "json", content="[]")
		with self.assertRaises(frappe.PermissionError):
			api.export_dataset(self.ds.name)

	def test_permission_denied_for_plain_user(self):
		if not frappe.db.exists("User", USER):
			frappe.get_doc({"doctype": "User", "email": USER, "first_name": "Evals", "send_welcome_email": 0}).insert()
		frappe.set_user(USER)
		with self.assertRaises(frappe.PermissionError):
			api.import_dataset(self.ds.name, "json", content="[]")
		with self.assertRaises(frappe.PermissionError):
			api.export_dataset(self.ds.name)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Evaluation Dataset", self.ds.name).check_permission("read")

	def test_flag_default_off(self):
		_set_flag(0)
		from huf.ai.evals.flags import evals_enabled
		self.assertFalse(evals_enabled())

	def test_validate_case_api(self):
		self.assertTrue(api.validate_case({"case_id": "a", "input_prompt": "x"})["valid"])
		self.assertFalse(api.validate_case(json.dumps({"case_id": "a"}))["valid"])
