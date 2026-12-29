"""GET /identity/users/{user} (Q-57 b): a service key re-checks a signed-in person's enabled flag and readable roles."""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf import permissions
from huf.ai.service_access import service_users
from huf.api.v1 import registry
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthorizationError, NotFoundError, ValidationError
from huf.api.v1.scopes import ALLOWED_SCOPES
from huf.api.v1.user_roles import handlers

ROLES = ("QK57 Owner", "QK57 Viewer", "QK57X Other")


class TestUserRoles(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		for role in ROLES:
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 0}).insert(ignore_permissions=True)
		self.email = f"qk57-{frappe.generate_hash(length=6)}@example.com"
		user = frappe.get_doc({"doctype": "User", "email": self.email, "first_name": "Q", "send_welcome_email": 0})
		user.insert(ignore_permissions=True)
		user.add_roles("QK57 Owner", "QK57X Other", "System Manager")

	def _conf(self, value):
		return patch.dict(frappe.conf, {handlers.CONFIG_KEY: value})

	def test_only_listed_roles_are_returned(self):
		with self._conf(["QK57 *"]):
			out = handlers.user_roles(self.email)
		self.assertEqual(out, {"user": self.email, "enabled": True, "roles": ["QK57 Owner"]})
		with self._conf(["QK57X Other", "Guest", "All", "Q*"]):  # exact name; automatic roles and a short prefix are ignored
			self.assertEqual(handlers.user_roles(self.email)["roles"], ["QK57X Other"])
		with self._conf("QK57 *, System Manager"):  # a comma-separated string works too
			self.assertEqual(handlers.user_roles(self.email)["roles"], ["QK57 Owner", "System Manager"])

	def test_no_readable_roles_configured_refuses(self):
		with self._conf(None), self.assertRaises(ValidationError):
			handlers.user_roles(self.email)
		with self._conf(["*", "ab*"]), self.assertRaises(ValidationError):
			handlers.user_roles(self.email)

	def test_disabled_and_unknown_users(self):
		frappe.db.set_value("User", self.email, "enabled", 0)
		with self._conf(["QK57 *"]):
			self.assertFalse(handlers.user_roles(self.email)["enabled"])
			with self.assertRaises(NotFoundError):
				handlers.user_roles("nobody-qk57@example.com")

	def test_scope_and_capability_are_both_required(self):
		key_ctx = RequestContext(user="caller@example.com", auth_mode=AuthMode.API_KEY, credential_scopes=frozenset({"runs:read"}))
		with self._conf(["QK57 *"]), self.assertRaises(AuthorizationError):
			handlers.handle_user_roles(key_ctx, self.email)
		ctx = RequestContext(user="caller@example.com", auth_mode=AuthMode.API_KEY, credential_scopes=frozenset({"identity:read"}))
		with self._conf(["QK57 *"]), patch.object(handlers, "has_capability", return_value=False) as cap:
			with self.assertRaises(AuthorizationError):
				handlers.handle_user_roles(ctx, self.email)
			self.assertEqual(cap.call_args.args, ("caller@example.com", "users.read_roles"))
		with self._conf(["QK57 *"]), patch.object(handlers, "has_capability", return_value=True):
			self.assertEqual(handlers.handle_user_roles(ctx, self.email)["roles"], ["QK57 Owner"])

	def test_an_identity_reader_service_user_may_call_it(self):
		service_users.ensure_service_role()
		frappe.set_user("Administrator")
		made = service_users.create_service_user(f"qk57-idr-{frappe.generate_hash(length=6)}", service_users.IDENTITY_READER_ROLE)
		self.assertEqual(made["scopes"], ["identity:read"])  # the preset's own default, nothing more
		svc = made["user"]
		permissions._bust_cache(svc)
		self.assertTrue(permissions.has_capability(svc, "users.read_roles"))
		self.assertFalse(permissions.has_capability(svc, "flows.create"))
		ctx = RequestContext(user=svc, auth_mode=AuthMode.API_KEY, credential_scopes=frozenset(made["scopes"]))
		with self._conf(["QK57 *"]):
			self.assertEqual(handlers.handle_user_roles(ctx, self.email)["roles"], ["QK57 Owner"])

	def test_identity_reading_is_opt_in_for_builder_keys(self):
		service_users.ensure_service_role()
		frappe.set_user("Administrator")
		made = service_users.create_service_user(f"qk57-bld-{frappe.generate_hash(length=6)}", service_users.SERVICE_ROLE)
		self.assertNotIn("identity:read", made["scopes"])
		ctx = RequestContext(user=made["user"], auth_mode=AuthMode.API_KEY, credential_scopes=frozenset(made["scopes"]))
		with self._conf(["QK57 *"]), self.assertRaises(AuthorizationError):
			handlers.handle_user_roles(ctx, self.email)
		asked = service_users.create_service_user(
			f"qk57-bld2-{frappe.generate_hash(length=6)}", service_users.SERVICE_ROLE, ["config:apply", "identity:read"]
		)
		self.assertEqual(asked["scopes"], ["config:apply", "identity:read"])  # still possible when asked for

	def test_the_presets_hold_what_they_say(self):
		service_users.ensure_service_role()
		caps = lambda role: sorted(frappe.get_all("Huf Role Permission", filters={"parent": role}, pluck="capability"))  # noqa: E731
		self.assertEqual(caps(service_users.IDENTITY_READER_ROLE), ["users.read_roles"])
		self.assertEqual(frappe.db.get_value("Huf Role", service_users.IDENTITY_READER_ROLE, "frappe_role"), service_users.IDENTITY_READER_ROLE)

	def test_a_site_whose_builder_role_already_reads_identity_keeps_it(self):
		"""Migration: keys made before keep working; ensure_service_role adds capabilities and never takes this one away."""
		service_users.ensure_service_role()
		role = frappe.get_doc("Huf Role", service_users.SERVICE_ROLE)
		if "users.read_roles" not in {r.capability for r in role.permissions}:
			role.append("permissions", {"capability": "users.read_roles"})
			role.save(ignore_permissions=True)
		service_users.ensure_service_role()
		kept = frappe.get_all("Huf Role Permission", filters={"parent": service_users.SERVICE_ROLE}, pluck="capability")
		self.assertIn("users.read_roles", kept)

	def test_wiring(self):
		self.assertIn("identity:read", ALLOWED_SCOPES)
		self.assertNotIn("identity:read", service_users.DEFAULT_SERVICE_SCOPES)
		self.assertIn("users.read_roles", permissions.CAPABILITIES)
		self.assertNotIn("users.read_roles", service_users.SERVICE_ROLE_CAPABILITIES)
		self.assertEqual(service_users.IDENTITY_READER_CAPABILITIES, ["users.read_roles"])
		self.assertEqual(service_users.ROLE_DEFAULT_SCOPES[service_users.IDENTITY_READER_ROLE], ["identity:read"])
		self.assertNotIn("users.read_roles", permissions.APP_GRANTABLE_CAPABILITIES)
		meta = Path(permissions.__file__).parent / "huf" / "doctype" / "huf_role_permission" / "huf_role_permission.json"
		options = next(f for f in json.loads(meta.read_text())["fields"] if f["fieldname"] == "capability")["options"]
		self.assertIn("users.read_roles", options.split("\n"))
		route = next(r for r in registry.ROUTES if r.operation_id == "getUserRoles")
		self.assertEqual((route.method, route.path, route.scope), ("GET", "/identity/users/{user}", "identity:read"))
