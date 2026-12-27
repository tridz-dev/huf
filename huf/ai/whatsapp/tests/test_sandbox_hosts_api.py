"""The sandbox Graph host allowlist: managed over the API (System Manager), read live without a restart (Q-28, Q-32)."""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.gateway_adapters.whatsapp_parts import sandbox_graph
from huf.ai.sandbox_graph import hosts as sandbox_hosts
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthorizationError, ValidationError
from huf.api.v1.sandbox_hosts import handlers


class TestSandboxHostsApi(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.dir = tempfile.mkdtemp()
		self.path = os.path.join(self.dir, "site_config.json")
		with open(self.path, "w") as handle:
			json.dump({"db_name": "x"}, handle)
		patcher = patch("frappe.get_site_path", side_effect=lambda *parts: os.path.join(self.dir, *parts))
		patcher.start()
		self.addCleanup(patcher.stop)
		conf = patch.dict(frappe.local.conf, {"whatsapp_sandbox_graph_hosts": []})
		conf.start()
		self.addCleanup(conf.stop)
		sandbox_hosts._FILE_CACHE.clear()
		self.addCleanup(sandbox_hosts._FILE_CACHE.clear)

	def _ctx(self, **kw):
		return RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION, **kw)

	def _call(self, fn, **form):
		frappe.local.form_dict = frappe._dict(form)
		return fn(self._ctx())

	def _file(self):
		with open(self.path) as handle:
			return json.load(handle)

	def test_add_list_remove_round_trip_takes_effect_at_once(self):
		self.assertFalse(sandbox_graph.is_sandbox_graph_url("http://emu.internal:8660/v21.0"))
		res = self._call(handlers.handle_add, host=" EMU.internal:8660 ")
		self.assertEqual(res["hosts"], [{"host": "emu.internal:8660", "managed": True}])
		self.assertEqual(self._file()["whatsapp_sandbox_graph_hosts"], ["emu.internal:8660"])
		self.assertEqual(self._file()["db_name"], "x")
		# the same process sees it without a restart, although frappe.conf was not touched
		self.assertTrue(sandbox_graph.is_sandbox_graph_url("http://emu.internal:8660/v21.0"))
		self.assertEqual(self._call(handlers.handle_list)["hosts"][0]["host"], "emu.internal:8660")
		self._call(handlers.handle_add, host="emu.internal:8660")  # idempotent
		self.assertEqual(self._file()["whatsapp_sandbox_graph_hosts"], ["emu.internal:8660"])
		self.assertEqual(self._call(handlers.handle_remove, host="emu.internal:8660")["hosts"], [])
		self.assertFalse(sandbox_graph.is_sandbox_graph_url("http://emu.internal:8660/v21.0"))

	def test_an_edit_of_the_file_by_an_operator_is_seen_too(self):
		self.assertEqual(sandbox_graph.sandbox_graph_hosts(), set())
		with open(self.path, "w") as handle:
			json.dump({"whatsapp_sandbox_graph_hosts": "a.internal:1, B.internal:2"}, handle)
		os.utime(self.path, ns=(10**18, 10**18))
		self.assertEqual(sandbox_graph.sandbox_graph_hosts(), {"a.internal:1", "b.internal:2"})

	def test_a_host_from_the_server_configuration_is_listed_but_not_removable(self):
		frappe.local.conf["whatsapp_sandbox_graph_hosts"] = ["fixed.internal:9"]
		self.assertEqual(self._call(handlers.handle_list)["hosts"], [{"host": "fixed.internal:9", "managed": False}])
		with self.assertRaises(ValidationError):
			self._call(handlers.handle_remove, host="fixed.internal:9")

	def test_bad_hosts_are_refused(self):
		for bad in ("", "http://x.internal", "x.internal/path", "user@x.internal", "x.internal:99999", "169.254.169.254", "x y"):
			with self.assertRaises(ValidationError, msg=bad):
				self._call(handlers.handle_add, host=bad)
		self.assertNotIn("whatsapp_sandbox_graph_hosts", self._file())

	def test_only_a_system_manager_may_manage_the_list(self):
		user = frappe.get_doc({"doctype": "User", "email": f"{frappe.generate_hash(length=8)}@example.com", "first_name": "Gw", "send_welcome_email": 0}).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)
		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(AuthorizationError):
			self._call(handlers.handle_add, host="emu.internal:8660")
		with self.assertRaises(AuthorizationError):
			self._call(handlers.handle_list)

	def test_the_credential_needs_the_sandbox_scope(self):
		frappe.local.form_dict = frappe._dict(host="emu.internal:8660")
		ctx = RequestContext(user="Administrator", auth_mode=AuthMode.API_KEY, credential_scopes=frozenset({"gateways:read"}))
		with self.assertRaises(AuthorizationError):
			handlers.handle_add(ctx)

	def test_link_local_check_is_in_normalise(self):
		self.assertEqual(sandbox_hosts.normalise_host("10.0.0.5:8660"), "10.0.0.5:8660")
