"""Channel Builder Service role preset and the create_service_user bootstrap."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.permissions_api import create_service_user
from huf.ai.service_access import service_users
from huf.api.v1.scopes import ALLOWED_SCOPES
from huf.huf.doctype.huf_api_key.huf_api_key import verify_key
from huf.permissions import CAPABILITIES, has_capability, is_gateway_admin
from huf.testing.factories import make_user

# What a channel builder is allowed to do: the contract the preset must satisfy.
CONTRACT = (
	"system.integrations.manage",
	"whatsapp.templates.manage",
	"whatsapp.flows.manage",
	"whatsapp.broadcasts.manage",
	"channels.reply",
	"flows.use",
	"flows.create",
	"flows.manage",
	"flows.publish_chat",
	"flows.publish_records",
	"agent.use",
	"agent.create",
	"agent.edit",
	"data.tables.manage",
)
# What it must never hold.
FORBIDDEN = ("flows.publish_sensitive", "users.manage", "users.invite", "roles.manage", "developer.keys.manage", "code_execution.run", "ssh.run")


class TestServiceUsers(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		service_users.ensure_service_role()
		self.created = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for email in self.created:
			frappe.db.delete("Huf API Key", {"owner": email})
			frappe.db.delete("Huf User Role", {"user": email})
			if frappe.db.exists("User", email):
				frappe.delete_doc("User", email, ignore_permissions=True, force=True)
		frappe.db.commit()

	def _create(self, name=None, **kwargs):
		name = name or f"svc-{frappe.generate_hash(length=6)}"
		out = create_service_user(name, kwargs.pop("huf_role", service_users.SERVICE_ROLE), **kwargs)
		self.created.append(out["user"])
		return out

	def test_preset_uses_only_known_capabilities_and_covers_the_contract(self):
		self.assertTrue(set(service_users.SERVICE_ROLE_CAPABILITIES) <= set(CAPABILITIES))
		self.assertTrue(set(CONTRACT) <= set(service_users.SERVICE_ROLE_CAPABILITIES))
		self.assertFalse(set(FORBIDDEN) & set(service_users.SERVICE_ROLE_CAPABILITIES))
		stored = set(frappe.get_all("Huf Role Permission", {"parent": service_users.SERVICE_ROLE}, pluck="capability"))
		self.assertTrue(set(service_users.SERVICE_ROLE_CAPABILITIES) <= stored)
		self.assertTrue(stored - set(service_users.SERVICE_ROLE_CAPABILITIES) <= set(service_users.KEPT_FROM_EARLIER))

	def test_ensure_service_role_is_idempotent_and_restores_removed_capability(self):
		doc = frappe.get_doc("Huf Role", service_users.SERVICE_ROLE)
		doc.set("permissions", [p for p in doc.permissions if p.capability != "channels.reply"])
		doc.save(ignore_permissions=True)
		service_users.ensure_service_role()
		service_users.ensure_service_role()
		caps = set(frappe.get_all("Huf Role Permission", {"parent": service_users.SERVICE_ROLE}, pluck="capability"))
		self.assertEqual(caps - set(service_users.KEPT_FROM_EARLIER), set(service_users.SERVICE_ROLE_CAPABILITIES))

	def test_ensure_service_role_takes_back_the_retired_broad_publish_capability(self):
		doc = frappe.get_doc("Huf Role", service_users.SERVICE_ROLE)
		doc.append("permissions", {"capability": "flows.publish_sensitive"})
		doc.save(ignore_permissions=True)
		service_users.ensure_service_role()
		caps = frappe.get_all("Huf Role Permission", {"parent": service_users.SERVICE_ROLE}, pluck="capability")
		self.assertNotIn("flows.publish_sensitive", caps)
		self.assertIn("flows.publish_chat", caps)

	def test_a_service_user_can_log_the_runs_it_starts_and_old_users_are_topped_up(self):
		user = self._create()["user"]
		self.assertIn("Huf Gateway User", frappe.get_roles(user))  # the runner role: own Agent Run / Agent Conversation
		for doctype in ("Agent Run", "Agent Conversation"):
			self.assertTrue(frappe.has_permission(doctype, "create", user=user), doctype)
		frappe.db.delete("Has Role", {"parent": user, "role": "Huf Gateway User"})
		frappe.clear_cache(user=user)
		self.assertNotIn("Huf Gateway User", frappe.get_roles(user))
		service_users.ensure_service_role()  # what migrate runs
		frappe.clear_cache(user=user)
		self.assertIn("Huf Gateway User", frappe.get_roles(user))

	def test_events_read_scope_is_reserved_and_default_scopes_are_valid(self):
		self.assertIn("events:read", ALLOWED_SCOPES)
		self.assertTrue(set(service_users.DEFAULT_SERVICE_SCOPES) <= ALLOWED_SCOPES)

	def test_service_user_passes_contract_without_system_manager(self):
		out = self._create()
		user = out["user"]
		self.assertNotIn("System Manager", frappe.get_roles(user))
		for cap in CONTRACT:
			self.assertTrue(has_capability(user, cap), cap)
		for cap in FORBIDDEN:
			self.assertFalse(has_capability(user, cap), cap)
		self.assertTrue(is_gateway_admin(user))
		self.assertEqual(frappe.db.get_value("Huf User Role", {"user": user}, "huf_role"), service_users.SERVICE_ROLE)

	def test_key_is_shown_once_and_limited_to_scopes(self):
		out = self._create()
		self.assertTrue(out["api_key"].startswith("huf_sk_"))
		self.assertEqual(out["scopes"], service_users.DEFAULT_SERVICE_SCOPES)
		key = verify_key(out["api_key"])
		self.assertIsNotNone(key)
		self.assertEqual(key.owner, out["user"])
		self.assertEqual(key.key_id, out["api_key_id"])
		self.assertEqual(json.loads(key.scopes), service_users.DEFAULT_SERVICE_SCOPES)
		self.assertNotEqual(key.hashed_secret, out["api_key"])
		stored = frappe.get_doc("Huf API Key", key.name).as_dict()
		self.assertNotIn(out["api_key"], json.dumps(stored, default=str))

	def test_custom_scopes_and_json_string_scopes(self):
		out = self._create(scopes=json.dumps(["config:apply", "events:read"]))
		self.assertEqual(out["scopes"], ["config:apply", "events:read"])

	def test_unknown_scope_unknown_role_and_duplicate_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			create_service_user("svc-badscope", service_users.SERVICE_ROLE, ["not:a-scope"])
		with self.assertRaises(frappe.ValidationError):
			create_service_user("svc-norole", "No Such Role")
		self.assertFalse(frappe.db.exists("User", "svc-badscope@service.huf"))
		out = self._create()
		with self.assertRaises(frappe.ValidationError):
			create_service_user(out["user"], service_users.SERVICE_ROLE)

	def test_caller_without_users_manage_is_refused_and_nothing_is_created(self):
		viewer = make_user(roles=("Huf Viewer",))
		self.addCleanup(lambda: frappe.delete_doc("User", viewer.name, ignore_permissions=True, force=True))
		frappe.set_user(viewer.name)
		with self.assertRaises(frappe.PermissionError):
			create_service_user("svc-denied", service_users.SERVICE_ROLE)
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("User", "svc-denied@service.huf"))

	def test_caller_cannot_assign_a_role_with_capabilities_they_lack(self):
		role = frappe.get_doc(
			{
				"doctype": "Huf Role",
				"role_name": f"Svc Limited {frappe.generate_hash(length=6)}",
				"frappe_role": "Huf User",
				"permissions": [{"capability": "users.manage"}, {"capability": "agent.use"}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("Huf Role", role.name, ignore_permissions=True, force=True))
		caller = make_user(roles=())
		self.addCleanup(lambda: frappe.delete_doc("User", caller.name, ignore_permissions=True, force=True))
		existing = frappe.db.get_value("Huf User Role", {"user": caller.name}, "name")
		if existing:
			frappe.db.set_value("Huf User Role", existing, {"huf_role": role.name, "enabled": 1})
		else:
			frappe.get_doc({"doctype": "Huf User Role", "user": caller.name, "huf_role": role.name, "enabled": 1}).insert(
				ignore_permissions=True
			)
		self.addCleanup(frappe.db.delete, "Huf User Role", {"user": caller.name})
		from huf.permissions import _bust_cache

		_bust_cache(caller.name)
		frappe.set_user(caller.name)
		with self.assertRaises(frappe.PermissionError):
			create_service_user("svc-escalate", service_users.SERVICE_ROLE)
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("User", "svc-escalate@service.huf"))
