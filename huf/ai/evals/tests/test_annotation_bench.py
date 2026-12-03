"""Bench tests: annotation state machine, approval separation, application targets, withdrawal.
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_annotation_bench
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import annotation
from huf.install import ensure_reviewer_role
from huf.testing.factories import make_agent


def _user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Ann", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	if roles:
		frappe.get_doc("User", email).add_roles(*roles)
	return email


class TestAnnotationBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		ensure_reviewer_role()
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 1)
		self.submitter = _user("ann_sub@example.com", ["Huf Manager", "Huf User"])
		self.reviewer = _user("ann_rev@example.com", ["Huf Reviewer", "Huf Manager"])
		self.stranger = _user("ann_str@example.com")
		self.ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "t04-ann-" + frappe.generate_hash(length=6)}
		).insert()
		conv = frappe.get_doc(
			{"doctype": "Agent Conversation", "title": "t", "status": "Active", "channel": "web"}
		).insert(ignore_mandatory=True)
		self.q = self._msg(conv.name, "user", "What is the refund window?", 1)
		self.a = self._msg(conv.name, "agent", "30 days.", 2)
		self.agent = make_agent().name
		self.fb = self._feedback()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _msg(self, conv, role, content, idx):
		return frappe.get_doc(
			{
				"doctype": "Agent Message",
				"conversation": conv,
				"role": role,
				"content": content,
				"conversation_index": idx,
				"kind": "Message",
				"is_agent_message": 1 if role == "agent" else 0,
			}
		).insert(ignore_mandatory=True).name

	def _feedback(self):
		frappe.set_user(self.submitter)
		name = frappe.get_doc(
			{
				"doctype": "Agent Run Feedback",
				"feedback": "Thumbs Down",
				"agent_message": self.a,
				"agent": self.agent,
			}
		).insert(ignore_permissions=True).name
		frappe.set_user("Administrator")
		return name

	def _pending(self, disposition):
		frappe.set_user(self.submitter)
		annotation.submit_correction(self.fb, "Refunds are accepted within 14 days.", disposition)

	def test_flag_off_blocks(self):
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 0)
		frappe.set_user(self.submitter)
		with self.assertRaises(frappe.PermissionError):
			annotation.submit_correction(self.fb, "x", "Memory")

	def test_stranger_cannot_submit(self):
		frappe.set_user(self.stranger)
		with self.assertRaises(frappe.PermissionError):
			annotation.submit_correction(self.fb, "x", "Memory")

	def test_validation(self):
		frappe.set_user(self.submitter)
		with self.assertRaises(frappe.ValidationError):
			annotation.submit_correction(self.fb, "  ", "Memory")
		with self.assertRaises(frappe.ValidationError):
			annotation.submit_correction(self.fb, "x", "Nope")

	def test_double_submit_blocked(self):
		self._pending("Memory")
		with self.assertRaises(frappe.ValidationError):
			annotation.submit_correction(self.fb, "again", "Memory")

	def test_submitter_cannot_approve_and_non_reviewer_denied(self):
		self._pending("Memory")
		frappe.set_user(self.submitter)
		with self.assertRaises(frappe.PermissionError):
			annotation.approve(self.fb)
		frappe.set_user(self.stranger)
		with self.assertRaises(frappe.PermissionError):
			annotation.approve(self.fb)

	def test_apply_requires_approval(self):
		self._pending("Memory")
		frappe.set_user(self.reviewer)
		with self.assertRaises(frappe.ValidationError):
			annotation.apply(self.fb)

	def test_memory_flow_and_withdraw(self):
		self._pending("Memory")
		frappe.set_user(self.reviewer)
		annotation.approve(self.fb)
		res = annotation.apply(self.fb)
		self.assertEqual(res["ref_doctype"], "Memory Record")
		self.assertEqual(annotation.apply(self.fb), res)  # idempotent
		self.assertEqual(frappe.db.get_value("Memory Record", res["ref_name"], "status"), "Active")
		annotation.withdraw(self.fb, "wrong")
		self.assertEqual(frappe.db.get_value("Memory Record", res["ref_name"], "status"), "Archived")
		row = frappe.get_doc("Agent Run Feedback", self.fb)
		self.assertEqual(row.review_status, "Withdrawn")
		events = [e["event"] for e in frappe.parse_json(row.provenance_json)["events"]]
		self.assertEqual(events, ["submitted", "approved", "applied", "withdrawn"])

	def test_eval_case_uses_correction(self):
		self._pending("Eval Case")
		frappe.set_user(self.reviewer)
		annotation.approve(self.fb)
		res = annotation.apply(self.fb, dataset=self.ds.name)
		case = frappe.get_doc("Evaluation Case", res["ref_name"])
		self.assertEqual(case.expected_output, "Refunds are accepted within 14 days.")
		self.assertEqual(case.input_prompt, "What is the refund window?")
		annotation.withdraw(self.fb)
		self.assertEqual(frappe.db.get_value("Evaluation Case", case.name, "enabled"), 0)

	def test_eval_case_needs_dataset(self):
		self._pending("Eval Case")
		frappe.set_user(self.reviewer)
		annotation.approve(self.fb)
		with self.assertRaises(frappe.ValidationError):
			annotation.apply(self.fb)

	def test_approved_response(self):
		self._pending("Approved Response")
		frappe.set_user(self.reviewer)
		annotation.approve(self.fb)
		res = annotation.apply(self.fb)
		ar = frappe.get_doc("Approved Response", res["ref_name"])
		self.assertEqual(ar.question, "What is the refund window?")
		self.assertTrue(ar.question_hash)
		annotation.withdraw(self.fb)
		self.assertEqual(frappe.db.get_value("Approved Response", ar.name, "status"), "Withdrawn")

	def test_knowledge_needs_corrections_source(self):
		self._pending("Knowledge")
		frappe.set_user(self.reviewer)
		annotation.approve(self.fb)
		if not frappe.db.exists("Knowledge Source", {"source_name": annotation.CORRECTIONS_SOURCE}):
			with self.assertRaises(frappe.ValidationError):
				annotation.apply(self.fb)

	def test_knowledge_input_created_in_corrections_source(self):
		src = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": "t04-corr-" + frappe.generate_hash(length=5),
				"knowledge_type": "sqlite_fts",
				"scope": "Site",
			}
		).insert(ignore_permissions=True)
		self._pending("Knowledge")
		frappe.set_user(self.reviewer)
		annotation.approve(self.fb)
		res = annotation.apply(self.fb, knowledge_source=src.name)
		self.assertEqual(res["ref_doctype"], "Knowledge Input")
		ki = frappe.get_doc("Knowledge Input", res["ref_name"])
		self.assertEqual(ki.knowledge_source, src.name)
		self.assertIn("14 days", ki.text)

	def test_reject_blocks_apply(self):
		self._pending("Memory")
		frappe.set_user(self.reviewer)
		annotation.reject(self.fb, "no")
		with self.assertRaises(frappe.ValidationError):
			annotation.apply(self.fb)

	def test_disposition_allowlist(self):
		frappe.set_user(self.submitter)
		old = frappe.conf.get("huf_annotation_dispositions")
		frappe.conf["huf_annotation_dispositions"] = ["Eval Case"]
		try:
			with self.assertRaises(frappe.PermissionError):
				annotation.submit_correction(self.fb, "x", "Memory")
		finally:
			if old is None:
				frappe.conf.pop("huf_annotation_dispositions", None)
			else:
				frappe.conf["huf_annotation_dispositions"] = old

	def test_rate_limit(self):
		old = frappe.conf.get("huf_annotation_rate_limit_per_hour")
		frappe.conf["huf_annotation_rate_limit_per_hour"] = 1
		try:
			self._pending("Memory")
			fb2 = self._feedback()
			frappe.set_user(self.submitter)
			with self.assertRaises(frappe.RateLimitExceededError):
				annotation.submit_correction(fb2, "x", "Memory")
		finally:
			if old is None:
				frappe.conf.pop("huf_annotation_rate_limit_per_hour", None)
			else:
				frappe.conf["huf_annotation_rate_limit_per_hour"] = old

	def test_reviewer_role_idempotent(self):
		ensure_reviewer_role()
		ensure_reviewer_role()
		self.assertEqual(frappe.db.count("Role", {"name": "Huf Reviewer"}), 1)

	def test_direct_edit_of_workflow_fields_blocked(self):
		frappe.set_user(self.reviewer)
		doc = frappe.get_doc("Agent Run Feedback", self.fb)
		doc.review_status = "Approved"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_insert_with_workflow_fields_blocked(self):
		frappe.set_user(self.submitter)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{
					"doctype": "Agent Run Feedback",
					"feedback": "Thumbs Down",
					"agent_message": self.a,
					"agent": self.agent,
					"review_status": "Approved",
				}
			).insert()
