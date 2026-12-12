"""Unified Executor registry tests (T01-PR12). Pure tests need no site;
``TestExecutorIntegration`` needs a bench (and redis for Desktop lease projection)."""

import ast
import inspect
import json
import unittest
from unittest.mock import patch

import frappe

from huf.ai.runtime import executors as ex
from huf.ai.runtime.core import ops


class TestOpsMove(unittest.TestCase):
	def test_core_ops_is_frappe_free(self):
		tree = ast.parse(inspect.getsource(ops))
		mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
		mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
		self.assertFalse({m for m in mods if m.split(".")[0] in ("frappe", "huf")})

	def test_desktop_executor_reexports_same_objects(self):
		from huf.ai.desktop import executor as desk

		for name in (
			"OP_CAPABILITY",
			"SKILL_OPS",
			"PROC_OPS",
			"MCP_OPS",
			"VALID_OPS",
			"MUTATING_OPS",
			"VALID_CAPABILITIES",
			"UNTRUSTED_OPS",
		):
			self.assertIs(getattr(desk, name), getattr(ops, name), name)

	def test_desktop_protocol_values_unchanged(self):
		self.assertEqual(ops.OP_CAPABILITY["fs.read"], "fs.read")
		self.assertEqual(ops.OP_CAPABILITY["exec.run"], "exec")
		self.assertEqual(ops.OP_CAPABILITY["mcp.call"], "mcp")
		self.assertIn("exec.run", ops.MUTATING_OPS)
		self.assertIn("browser", ops.VALID_CAPABILITIES)
		self.assertEqual(len(ops.OP_CAPABILITY), 18)

	def test_headless_scope_partition(self):
		self.assertFalse(ops.HEADLESS_IMPLEMENTED_OPS & ops.HEADLESS_DEFERRED_OPS)
		for op in (
			"fs.read",
			"exec.run",
			"mcp.call",
			"browser.screenshot",
			"artifact.upload",
			"artifact.download",
		):
			self.assertIn(op, ops.HEADLESS_IMPLEMENTED_OPS)
		for op in ("skill.exec", "proc.start"):
			self.assertIn(op, ops.HEADLESS_DEFERRED_OPS)

	def test_op_scope_lists_every_op(self):
		table = ex.op_scope()
		self.assertEqual(set(table), ops.HEADLESS_IMPLEMENTED_OPS | ops.HEADLESS_DEFERRED_OPS)
		self.assertEqual(table["fs.read"]["status"], "implemented")
		self.assertEqual(table["skill.read"]["status"], "deferred")
		self.assertEqual(table["browser.screenshot"]["capability"], "browser")


class TestPermissionLogic(unittest.TestCase):
	def _doc(self, **kw):
		return frappe._dict({"owner_scope": "site", "owner_user": None, **kw})

	def test_user_scope_only_owner(self):
		d = self._doc(owner_scope="user", owner_user="a@x.com")
		with (
			patch.object(ex, "_is_admin", return_value=False),
			patch.object(ex, "_can_manage", return_value=True),
		):
			self.assertTrue(ex.has_doc_permission(d, "a@x.com", "read"))
			self.assertTrue(ex.has_doc_permission(d, "a@x.com", "write"))
			self.assertFalse(ex.has_doc_permission(d, "b@x.com", "read"))
			self.assertFalse(ex.has_doc_permission(d, "b@x.com", "write"))

	def test_owner_without_manage_cannot_write(self):
		d = self._doc(owner_scope="user", owner_user="a@x.com")
		with (
			patch.object(ex, "_is_admin", return_value=False),
			patch.object(ex, "_can_manage", return_value=False),
		):
			self.assertTrue(ex.has_doc_permission(d, "a@x.com", "read"))
			self.assertFalse(ex.has_doc_permission(d, "a@x.com", "write"))

	def test_site_and_pool_scope(self):
		with (
			patch.object(ex, "_is_admin", return_value=False),
			patch.object(ex, "_can_manage", return_value=False),
		):
			self.assertTrue(ex.has_doc_permission(self._doc(), "u", "read"))
			self.assertFalse(ex.has_doc_permission(self._doc(), "u", "write"))
			self.assertFalse(ex.has_doc_permission(self._doc(owner_scope="pool"), "u", "read"))
		with (
			patch.object(ex, "_is_admin", return_value=False),
			patch.object(ex, "_can_manage", return_value=True),
		):
			self.assertTrue(ex.has_doc_permission(self._doc(owner_scope="pool"), "u", "read"))
			self.assertFalse(ex.has_doc_permission(self._doc(owner_scope="pool"), "u", "delete"))

	def test_admin_sees_everything(self):
		d = self._doc(owner_scope="user", owner_user="a@x.com")
		with patch.object(ex, "_is_admin", return_value=True):
			self.assertTrue(ex.has_doc_permission(d, "root", "write"))

	def test_default_role_capability_map(self):
		from huf.permissions import CAPABILITIES, DEFAULT_ROLE_CAPABILITIES

		self.assertIn("executor.manage", CAPABILITIES)
		self.assertIn("executor.manage", DEFAULT_ROLE_CAPABILITIES["Huf Admin"])
		self.assertIn("executor.manage", DEFAULT_ROLE_CAPABILITIES["Huf Manager"])
		for role in ("Huf User", "Huf Viewer", "Huf Gateway User"):
			self.assertNotIn("executor.manage", DEFAULT_ROLE_CAPABILITIES[role], role)

	def test_loads_tolerates_garbage(self):
		self.assertEqual(ex._loads("not json"), {})
		self.assertEqual(ex._loads("[1]"), {})
		self.assertEqual(ex._loads(None), {})
		self.assertEqual(ex._loads('{"a": 1}'), {"a": 1})


class TestExecutorIntegration(unittest.TestCase):
	"""Needs a bench."""

	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		cls.u1 = cls._user("t-exec-u1@example.com")
		cls.u2 = cls._user("t-exec-u2@example.com")
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for u in (cls.u1, cls.u2):
			frappe.delete_doc("User", u, force=True, ignore_permissions=True)
		frappe.db.commit()

	@staticmethod
	def _user(email):
		if frappe.db.exists("User", email):
			return email
		doc = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "T", "send_welcome_email": 0, "enabled": 1}
		)
		doc.append("roles", {"role": "Huf Manager"})
		doc.insert(ignore_permissions=True)
		return email

	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _mk(self, name, **kw):
		d = {"doctype": "Executor", "executor_name": name, "kind": "remote_headless", "owner_scope": "site"}
		d.update(kw)
		return frappe.get_doc(d).insert()

	def test_doctype_exists_with_expected_kinds(self):
		meta = frappe.get_meta("Executor")
		self.assertEqual(set(meta.get_field("kind").options.split("\n")), set(ex.KINDS))
		self.assertEqual(set(meta.get_field("owner_scope").options.split("\n")), set(ex.OWNER_SCOPES))

	def test_validation(self):
		with self.assertRaises(frappe.ValidationError):
			self._mk("t-ex-nouser", owner_scope="user")
		with self.assertRaises(frappe.ValidationError):
			self._mk("t-ex-nopool", owner_scope="pool")
		with self.assertRaises(frappe.ValidationError):
			self._mk("t-ex-desk", kind="desktop")
		with self.assertRaises(frappe.ValidationError):
			self._mk("t-ex-caps", capabilities="[1,2]")

	def test_user_scope_visibility_second_user_denied(self):
		self._mk("t-ex-mine", owner_scope="user", owner_user=self.u1)
		self._mk("t-ex-site")
		frappe.db.commit()
		try:
			ids1 = {r["id"] for r in ex.list_executors(self.u1)}
			ids2 = {r["id"] for r in ex.list_executors(self.u2)}
			self.assertIn("t-ex-mine", ids1)
			self.assertNotIn("t-ex-mine", ids2)
			self.assertIn("t-ex-site", ids2)
			self.assertEqual(ex.describe("t-ex-mine", self.u1)["id"], "t-ex-mine")
			with self.assertRaises(frappe.PermissionError):
				ex.describe("t-ex-mine", self.u2)
			with self.assertRaises(frappe.PermissionError):
				ex.resolve("t-ex-mine", self.u2)
			with self.assertRaises(frappe.DoesNotExistError):
				ex.describe("t-ex-ghost", self.u2)
			# list-view SQL filter and document check agree
			frappe.set_user(self.u2)
			names = frappe.get_list("Executor", pluck="name")
			self.assertNotIn("t-ex-mine", names)
			self.assertFalse(frappe.has_permission("Executor", "read", "t-ex-mine", user=self.u2))
			frappe.set_user(self.u1)
			self.assertIn("t-ex-mine", frappe.get_list("Executor", pluck="name"))
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback()
			for n in ("t-ex-mine", "t-ex-site"):
				frappe.delete_doc("Executor", n, force=True, ignore_permissions=True)
			frappe.db.commit()

	def test_manage_own_entries_only(self):
		frappe.set_user(self.u1)
		own = self._mk("t-ex-own1", owner_scope="user", owner_user=self.u1)
		self.assertEqual(own.owner_user, self.u1)
		with self.assertRaises(frappe.PermissionError):
			self._mk("t-ex-forother", owner_scope="user", owner_user=self.u2)
		with self.assertRaises(frappe.PermissionError):
			self._mk("t-ex-sitelevel", owner_scope="site")
		frappe.set_user(self.u2)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Executor", "t-ex-own1").save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Executor", "t-ex-own1")

	def test_runner_backed_inherits_caps_and_status(self):
		pool = (
			frappe.get_doc(
				{"doctype": "Runtime Pool", "pool_name": "t-ex-pool", "queue_name": "huf-t-ex-pool"}
			)
			.insert()
			.name
		)
		from huf.ai.runtime import runners

		rn = runners.create_runner("t-ex-runner", pool)["runner"]
		frappe.db.set_value(
			"Runner",
			rn,
			{
				"status": "Online",
				"capabilities": json.dumps({"executor": "headless", "ops": ["fs.read", "exec.run"]}),
			},
		)
		self._mk("t-ex-hl", runner=rn, pool=pool)
		info = ex.describe("t-ex-hl", "Administrator")
		self.assertEqual(info["status"], "Online")
		self.assertEqual(info["ops"], ["fs.read", "exec.run"])
		self.assertEqual(info["op_scope"]["skill.exec"]["status"], "deferred")
		self.assertEqual(ex.resolve("t-ex-hl", "Administrator", op="fs.read")["id"], "t-ex-hl")
		with self.assertRaises(frappe.ValidationError):
			ex.resolve("t-ex-hl", "Administrator", op="fs.write")
		frappe.db.set_value("Runner", rn, "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			ex.resolve("t-ex-hl", "Administrator")
		other = (
			frappe.get_doc(
				{"doctype": "Runtime Pool", "pool_name": "t-ex-pool2", "queue_name": "huf-t-ex-pool2"}
			)
			.insert()
			.name
		)
		with self.assertRaises(frappe.ValidationError):
			self._mk("t-ex-badpool", runner=rn, pool=other)

	def test_runner_registration_accepts_headless_caps(self):
		from huf.ai.runtime import runners

		caps = runners.normalize_capabilities(
			{"executor": "headless", "ops": ["fs.read", "bogus.op"], "x": 1}
		)
		self.assertEqual(caps, {"executor": "headless", "ops": ["fs.read"]})
		with self.assertRaises(frappe.ValidationError):
			runners.normalize_capabilities({"executor": "evil"})
		with self.assertRaises(frappe.ValidationError):
			runners.normalize_capabilities({"ops": "fs.read"})

	def test_desktop_fake_lease_is_projected_for_owner_only(self):
		from huf.ai.desktop import executor as desk

		eid = "t-exec-desk-0001"
		lease = {
			"user": self.u1,
			"capabilities": ["fs.read", "exec"],
			"workspace": {"label": "proj", "fingerprint": "ab" * 8, "permission_mode": "ask"},
		}
		desk._put_lease(eid, lease)
		desk._index_add(self.u1, eid)
		try:
			rows = {r["id"]: r for r in ex.list_executors(self.u1)}
			self.assertIn(eid, rows)
			self.assertEqual(rows[eid]["kind"], "desktop")
			self.assertEqual(rows[eid]["source"], "desktop_lease")
			self.assertEqual(rows[eid]["status"], "Online")
			self.assertNotIn(eid, {r["id"] for r in ex.list_executors(self.u2)})
			info = ex.describe(eid, self.u1)
			self.assertIn("fs.read", info["ops"])
			self.assertIn("exec.run", info["ops"])
			self.assertNotIn("fs.write", info["ops"])
			with self.assertRaises(frappe.DoesNotExistError):
				ex.describe(eid, self.u2)
			self.assertEqual([r["id"] for r in ex.list_executors(self.u1, kind="desktop")], [eid])
			self.assertNotIn(eid, {r["id"] for r in ex.list_executors(self.u1, kind="remote_headless")})
			# projection is read-only: the lease is untouched
			self.assertEqual(desk._get_lease(eid)["user"], self.u1)
		finally:
			desk._delete(desk._lease_key(eid))
			desk._index_remove(self.u1, eid)
		self.assertNotIn(eid, {r["id"] for r in ex.list_executors(self.u1)})

	def test_desktop_projection_survives_cache_failure(self):
		from huf.ai.desktop import executor as desk

		with patch.object(desk, "_raw_client", side_effect=RuntimeError("redis down")):
			self.assertEqual(ex.project_desktop(self.u1), [])

	def test_whitelisted_api_scoped_to_session_user(self):
		self._mk("t-ex-api-user", owner_scope="user", owner_user=self.u1)
		frappe.set_user(self.u2)
		self.assertNotIn("t-ex-api-user", {r["id"] for r in ex.list_my_executors()})
		with self.assertRaises(frappe.PermissionError):
			ex.describe_executor("t-ex-api-user")
