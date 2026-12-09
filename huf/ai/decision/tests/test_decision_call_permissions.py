"""Tests for Decision Call visibility permissions (D5).

Tests that Decision Call visibility follows its originating run (Agent Run / Flow Run / Automation),
and that calls with no origin (Playground, API) are visible to their owner and decision.admin.
"""

import uuid

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision.tests._helpers import unthrottled_users
from huf.permissions import DEFAULT_ROLE_CAPABILITIES

from huf.ai.decision.tests._helpers import make_user_unthrottled as make_user
from huf.testing.factories import (
	make_agent_run,
	make_automation,
)


class TestDecisionCallPermissions(IntegrationTestCase):
	"""Test Decision Call permission query and has_permission logic."""

	def setUp(self):
		"""Create test users and documents."""
		frappe.set_user("Administrator")

		# Create test users
		self.huf_manager = make_user(
			first_name="HUF Manager",
			roles=("Huf Manager",)
		).email
		self.huf_user = make_user(
			first_name="HUF User",
			roles=("Huf User",)
		).email
		self.other_user = make_user(
			first_name="Other User",
			roles=("Huf User",)
		).email

		# Create agent run and automation as huf_user by setting owner
		# We stay as Administrator for creating documents
		run = make_agent_run()
		# Update owner to huf_user
		frappe.db.set_value("Agent Run", run.name, "owner", self.huf_user)
		self.agent_run = run.name

		automation = make_automation()
		frappe.db.set_value("Automation", automation.name, "owner", self.huf_user)
		self.automation = automation.name

		# Create a test policy
		self._get_or_create_test_policy()

	def tearDown(self):
		"""Clean up test data."""
		frappe.set_user("Administrator")
		# No commit: the class-level rollback discards the users, runs and calls made here.
		# Committing would persist them (and their AI Provider / AI Model rows) on the site.

	def _get_or_create_test_policy(self):
		"""Get or create a test Decision Policy."""
		if not frappe.db.exists("Decision Policy", "test-policy-perms"):
			policy = frappe.get_doc({
				"doctype": "Decision Policy",
				"policy_name": "test-policy-perms",
				"title": "Test Policy Permissions",
				"status": "draft",
				"policy_class": "classifier",
				"definition": {"name": "test", "type": "classifier"},
			})
			policy.insert(ignore_permissions=True)
		return "test-policy-perms"

	def _make_call_id(self, prefix):
		"""Generate a unique call_id."""
		return f"{prefix}-{frappe.generate_hash(length=8)}"

	def test_admin_sees_all_calls(self):
		"""Test that System Manager can see all Decision Calls."""
		frappe.set_user(self.huf_user)
		call = frappe.get_doc({
			"doctype": "Decision Call",
			"call_id": self._make_call_id("test-admin-all"),
			"policy": self._get_or_create_test_policy(),
			"status": "success",
			"surface": "playground",
			"agent_run": self.agent_run,
		})
		call.insert(ignore_permissions=True)

		# System Manager should see it
		self.assertTrue(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user="Administrator")
		)

	def test_user_sees_own_no_origin_calls(self):
		"""Test that user can see their own Playground/API calls (no origin)."""
		frappe.set_user(self.huf_user)
		call = frappe.get_doc({
			"doctype": "Decision Call",
			"call_id": self._make_call_id("test-own-no-origin"),
			"policy": self._get_or_create_test_policy(),
			"status": "success",
			"surface": "api",
			"owner_user": self.huf_user,
		})
		call.insert(ignore_permissions=True)

		# User should see their own call
		self.assertTrue(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user=self.huf_user)
		)

		# Other user should not see it
		self.assertFalse(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user=self.other_user)
		)

	def test_user_sees_calls_from_own_agent_run(self):
		"""Test that user can see Decision Calls from Agent Runs they own."""
		frappe.set_user(self.huf_user)
		call = frappe.get_doc({
			"doctype": "Decision Call",
			"call_id": self._make_call_id("test-own-agent-run"),
			"policy": self._get_or_create_test_policy(),
			"status": "success",
			"surface": "playground",
			"agent_run": self.agent_run,
		})
		call.insert(ignore_permissions=True)

		# huf_user owns the agent_run, should see this call
		self.assertTrue(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user=self.huf_user)
		)

		# other_user should not see it
		self.assertFalse(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user=self.other_user)
		)

	def test_user_sees_calls_from_own_automation(self):
		"""Test that user can see Decision Calls from Automations they own."""
		frappe.set_user(self.huf_user)
		call = frappe.get_doc({
			"doctype": "Decision Call",
			"call_id": self._make_call_id("test-own-automation"),
			"policy": self._get_or_create_test_policy(),
			"status": "success",
			"surface": "playground",
			"automation": self.automation,
		})
		call.insert(ignore_permissions=True)

		# huf_user owns the automation, should see this call
		self.assertTrue(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user=self.huf_user)
		)

		# other_user should not see it
		self.assertFalse(
			frappe.has_permission("Decision Call", doc=call.name, ptype="read", user=self.other_user)
		)


# --- Doctype-level role matrix (Frappe roles vs huf.permissions capability model) ---

ALL_DOCTYPES = (
	"Decision Call",
	"Decision Policy",
	"Decision Policy Version",
	"Decision Model",
	"Decision Model Family",
	"Decision Model Class",
	"Decision Deployment",
	"Decision Eval Set",
	"Decision Eval Run",
)
# Child tables carry no permission block of their own: they inherit the parent's.
CHILD_DOCTYPES = ("Decision Eval Case", "Decision Eval Result", "Agent Decision Binding")

R, RW, RWC, RWCD, NONE = "r", "rw", "rwc", "rwcd", ""

# Frappe role -> expected access on every top-level decision doctype.
EXPECTED = {
	"System Manager": RWCD,
	"Huf Admin": RWC,  # Huf Admin alone resolves to the Huf Manager capability set
	"Huf Manager": RWC,
	"Huf User": R,
	"Huf Viewer": NONE,  # no decision.* capability in DEFAULT_ROLE_CAPABILITIES
	"Huf Gateway User": NONE,
}
# Huf Admin holds every right Huf Manager holds, Decision Call included (see
# huf/ai/tests/test_huf_admin_permission_matrix.py).
EXPECTED_DELETE_EXCEPTIONS = {("Huf Manager", "Decision Eval Set"): RWCD, ("Huf Admin", "Decision Eval Set"): RWCD}

PTYPES = {"r": "read", "w": "write", "c": "create", "d": "delete"}


class TestDecisionDoctypePermissionMatrix(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.users = {}
		with unthrottled_users():
			for role in EXPECTED:
				if not frappe.db.exists("Role", role):
					frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)
				email = f"huf-factory-test-perm-{uuid.uuid4().hex[:8]}@example.com"
				user = frappe.get_doc({
					"doctype": "User", "email": email, "first_name": "Perm",
					"send_welcome_email": 0, "user_type": "System User",
				})
				user.insert(ignore_permissions=True)
				# Replace whatever default roles the install hooks gave, so the user holds
				# exactly the role under test.
				# Write Has Role rows directly so the install hooks that mirror Huf roles
				# cannot add or remove anything: the user holds exactly the role under test.
				frappe.db.delete("Has Role", {"parent": email, "parenttype": "User"})
				frappe.get_doc({
					"doctype": "Has Role", "parent": email, "parenttype": "User",
					"parentfield": "roles", "role": role,
				}).insert(ignore_permissions=True)
				frappe.clear_cache(user=email)
				cls.users[role] = email
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for email in cls.users.values():
			for row in frappe.get_all("Huf User Role", filters={"user": email}, pluck="name"):
				frappe.delete_doc("Huf User Role", row, force=True, ignore_permissions=True)
			frappe.delete_doc("User", email, force=True, ignore_permissions=True, ignore_missing=True)
		frappe.db.commit()
		super().tearDownClass()

	def test_users_hold_only_the_role_under_test(self):
		for role, email in self.users.items():
			held = {r for r in frappe.get_roles(email) if r.startswith("Huf") or r == "System Manager"}
			self.assertEqual(held, {role}, f"{role}: {held}")

	def test_matrix(self):
		for role, email in self.users.items():
			for doctype in ALL_DOCTYPES:
				expected = EXPECTED_DELETE_EXCEPTIONS.get((role, doctype), EXPECTED[role])
				for letter, ptype in PTYPES.items():
					got = bool(frappe.has_permission(doctype, ptype, user=email))
					self.assertEqual(got, letter in expected, f"{role} {ptype} {doctype}: got {got}")

	def test_huf_admin_matches_capability_model(self):
		# The doctype blocks and the capability model must not drift: every role that
		# holds decision.run may read decision doctypes, and one that holds none may not.
		for role, email in self.users.items():
			caps = DEFAULT_ROLE_CAPABILITIES.get(role)
			if caps is None:
				continue
			can_run = "decision.run" in caps
			self.assertEqual(bool(frappe.has_permission("Decision Call", "read", user=email)), can_run, role)

	def test_child_tables_inherit_parent_blocks(self):
		for doctype in CHILD_DOCTYPES:
			meta = frappe.get_meta(doctype)
			self.assertTrue(meta.istable, doctype)
			if meta.permissions:
				roles = {p.role for p in meta.permissions}
				self.assertIn("Huf Admin", roles, doctype)

	def test_huf_admin_reads_another_users_call(self):
		from huf.huf.doctype.decision_call.decision_call import has_permission

		doc = frappe._dict(agent_run=None, flow_run=None, automation=None, owner_user="someone-else@example.com")
		admin = self.users["Huf Admin"]
		self.assertTrue(has_permission(doc, "read", admin))
		self.assertFalse(has_permission(doc, "read", self.users["Huf User"]))
		self.assertFalse(has_permission(doc, "read", self.users["Huf Viewer"]))
