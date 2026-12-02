"""Bench tests for knowledge_eval permission handling.
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_knowledge_eval_bench
"""
import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import knowledge_eval as ke

STRANGER = "ke_stranger@example.com"


class TestKnowledgeEvalBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		if not frappe.db.exists("User", STRANGER):
			frappe.get_doc({"doctype": "User", "email": STRANGER, "first_name": "S", "send_welcome_email": 0}).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_impersonation_restores_user(self):
		with self.assertRaises(RuntimeError):
			with ke.impersonate(STRANGER):
				self.assertEqual(frappe.session.user, STRANGER)
				raise RuntimeError("x")
		self.assertEqual(frappe.session.user, "Administrator")

	def test_non_privileged_cannot_impersonate(self):
		frappe.set_user(STRANGER)
		with self.assertRaises(frappe.PermissionError):
			with ke.impersonate("Administrator"):
				pass
		self.assertEqual(frappe.session.user, STRANGER)

	def test_allowlist_permits(self):
		frappe.set_user(STRANGER)
		with ke.impersonate("Administrator", allowlist=[STRANGER]):
			self.assertEqual(frappe.session.user, "Administrator")
		self.assertEqual(frappe.session.user, STRANGER)

	def test_denied_user_gets_no_results(self):
		doc = frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": "ke-" + frappe.generate_hash(length=6),
			 "knowledge_type": "sqlite_fts", "scope": "Global"}
		).insert()
		src = [doc.name]
		out = ke.evaluate_case(
			"anything", {"permission": {"as_user": STRANGER, "expect": "denied"}}, [src[0]]
		)
		self.assertEqual(out["status"], "Pass")
		self.assertEqual(frappe.session.user, "Administrator")
