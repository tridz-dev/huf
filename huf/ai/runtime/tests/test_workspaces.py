"""Workspace + Workspace Binding tests (T01-PR13).

Pure classes need no site; ``TestWorkspaceIntegration`` needs a bench + redis.
"""

import os
import shutil
import unittest
from unittest.mock import patch

import frappe

from huf.ai.runtime import workspaces as ws
from huf.ai.runtime.providers import docker_local as dl


class TestPure(unittest.TestCase):
	def test_volume_name(self):
		self.assertEqual(ws.volume_name("AbC123"), "huf-ws-abc123")

	def test_ids_rejected(self):
		for bad in ("", "../x", "a/b", "a b", "-x", None, "x" * 80):
			with self.assertRaises(ws.WorkspaceError):
				ws.volume_name(bad)

	def test_docker_argv_without_workspace_is_unchanged(self):
		argv = dl.build_argv("r1", "python:3.12-slim")
		self.assertNotIn("--mount", argv)

	def test_docker_argv_mounts_named_volume(self):
		argv = dl.build_argv("r1", "python:3.12-slim", workspace={"volume": "huf-ws-abc", "mode": "rw"})
		i = argv.index("--mount")
		self.assertEqual(argv[i + 1], "type=volume,src=huf-ws-abc,dst=/workspace")
		self.assertLess(i, argv.index("python:3.12-slim"))

	def test_docker_argv_ro(self):
		argv = dl.build_argv("r1", "python:3.12-slim", workspace={"volume": "huf-ws-abc", "mode": "ro"})
		self.assertTrue(argv[argv.index("--mount") + 1].endswith(",readonly"))

	def test_docker_argv_rejects_foreign_volume(self):
		for vol in ("/etc", "other-vol", "huf-ws-a,src=/", "huf-ws-A b", ""):
			with self.assertRaises(dl.ProviderError):
				dl.build_argv("r1", "python:3.12-slim", workspace={"volume": vol, "mode": "rw"})


class TestWorkspaceIntegration(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		cls.u1, cls.u2 = "t-ws-1@example.com", "t-ws-2@example.com"
		for email in (cls.u1, cls.u2):
			if not frappe.db.exists("User", email):
				d = frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": "T", "send_welcome_email": 0}
				)
				d.append("roles", {"role": "Huf User"})
				d.insert(ignore_permissions=True)
		frappe.db.commit()
		cls.created = []

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for dt in ("Workspace Binding", "Huf Workspace"):
			for n in frappe.get_all(dt, pluck="name"):
				frappe.delete_doc(dt, n, force=True, ignore_permissions=True)
		for u in (cls.u1, cls.u2):
			frappe.delete_doc("User", u, force=True, ignore_permissions=True)
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _ws(self, **kw):
		d = {
			"doctype": "Huf Workspace",
			"workspace_name": "w",
			"backing": "site_files",
			"owner_user": self.u1,
		}
		d.update(kw)
		return frappe.get_doc(d).insert(ignore_permissions=True)

	def _conv(self):
		return (
			frappe.get_doc(
				{
					"doctype": "Agent Conversation",
					"title": "t-ws",
					"session_id": frappe.generate_hash(length=12),
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _bind(self, w, name=None, mode="rw", doctype="Agent Conversation", conv=None):
		name = conv or self._conv()
		with patch.object(ws, "check_bound_permission"):
			return frappe.get_doc(
				{
					"doctype": "Workspace Binding",
					"workspace": w.name,
					"bound_doctype": doctype,
					"bound_name": name,
					"mode": mode,
				}
			).insert(ignore_permissions=True)

	def test_doctype_does_not_shadow_core_workspace(self):
		self.assertTrue(frappe.db.exists("DocType", "Huf Workspace"))
		self.assertEqual(frappe.db.get_value("DocType", "Workspace", "module"), "Desk")

	def test_docker_volume_name_and_site_path(self):
		w = self._ws(backing="docker_volume")
		self.assertEqual(w.volume_name, f"huf-ws-{w.name}")
		s = self._ws()
		p = ws.site_files_path(s.name)
		self.assertTrue(os.path.isdir(p))
		self.assertIn(os.path.join("private", "files", "huf_workspaces", s.name), p)
		shutil.rmtree(p, ignore_errors=True)

	def test_negative_cap_and_bad_manifest(self):
		with self.assertRaises(frappe.ValidationError):
			self._ws(size_cap_mb=-1)
		with self.assertRaises(frappe.ValidationError):
			self._ws(dependency_manifest="{not json")

	def test_backing_immutable(self):
		w = self._ws()
		w.backing = "docker_volume"
		with self.assertRaises(frappe.ValidationError):
			w.save(ignore_permissions=True)

	def test_binding_requires_permission_on_bound_doc(self):
		w = self._ws()
		with (
			patch.object(ws.frappe, "has_permission", return_value=False),
			patch.object(ws.frappe.db, "exists", return_value=True),
		):
			with self.assertRaises(frappe.PermissionError):
				ws.check_bound_permission("Agent", "a1", "rw", self.u1)

	def test_ro_needs_only_read(self):
		seen = []

		def hp(dt, ptype, doc=None, user=None):
			seen.append(ptype)
			return True

		with (
			patch.object(ws.frappe, "has_permission", hp),
			patch.object(ws.frappe.db, "exists", return_value=True),
		):
			ws.check_bound_permission("Agent", "a1", "ro", self.u1)
			ws.check_bound_permission("Agent", "a1", "rw", self.u1)
		self.assertEqual(seen, ["read", "write"])

	def test_unsupported_bound_doctype(self):
		with self.assertRaises(ws.WorkspaceError):
			ws.check_bound_permission("User", "x", "rw", self.u1)

	def test_cross_tenant_binding_denied(self):
		w = self._ws(owner_user=self.u1)
		cn = self._conv()
		frappe.set_user(self.u2)
		with patch.object(ws, "check_bound_permission"), patch.object(ws, "has_manage", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(
					{
						"doctype": "Workspace Binding",
						"workspace": w.name,
						"bound_doctype": "Agent Conversation",
						"bound_name": cn,
						"mode": "rw",
					}
				).insert(ignore_permissions=True)

	def test_one_active_binding_per_target(self):
		w = self._ws()
		b = self._bind(w)
		with self.assertRaises(frappe.ValidationError):
			self._bind(w, conv=b.bound_name)

	def test_resolve_mount_none_without_binding_legacy(self):
		with patch.object(ws.frappe.db, "get_value", return_value=None):
			self.assertIsNone(ws.resolve_mount("conv-nobind", "Administrator"))
		self.assertTrue(ws.legacy_descriptor("c")["implicit"])

	def test_resolve_mount_mode_and_path(self):
		w = self._ws(size_cap_mb=7)
		b = self._bind(w, mode="ro")
		with patch.object(ws, "check_bound_permission"):
			m = ws.resolve_mount(b.bound_name, self.u1)
		self.assertEqual(
			(m["workspace"], m["mode"], m["backing"], m["size_cap_mb"]), (w.name, "ro", "site_files", 7)
		)
		self.assertTrue(m["path"].endswith(w.name))

	def test_mount_by_another_user_denied(self):
		w = self._ws(owner_user=self.u1)
		b = self._bind(w)
		with patch.object(ws, "check_bound_permission"), patch.object(ws, "has_manage", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				ws.resolve_mount(b.bound_name, self.u2)

	def test_mount_rechecks_bound_permission_every_call(self):
		w = self._ws()
		b = self._bind(w)
		with patch.object(ws, "check_bound_permission", side_effect=frappe.PermissionError) as chk:
			with self.assertRaises(frappe.PermissionError):
				ws.resolve_mount(b.bound_name, self.u1)
		self.assertEqual(chk.call_count, 1)

	def test_disabled_workspace_not_mountable(self):
		w = self._ws(disabled=1)
		b = self._bind(w)
		with patch.object(ws, "check_bound_permission"):
			with self.assertRaises(ws.WorkspaceError):
				ws.resolve_mount(b.bound_name, self.u1)

	def test_lock_exclusive_and_release(self):
		t = ws.acquire_lock("lockws1", ttl=30)
		try:
			with self.assertRaises(ws.WorkspaceLocked):
				ws.acquire_lock("lockws1")
			self.assertFalse(ws.release_lock("lockws1", "not-the-holder"))
		finally:
			self.assertTrue(ws.release_lock("lockws1", t))
		with ws.workspace_lock("lockws1"):
			pass
		with ws.workspace_lock("lockws1"):
			pass

	def test_list_visibility_filter(self):
		self._ws(workspace_name="mine", owner_user=self.u1)
		self._ws(workspace_name="theirs", owner_user=self.u2)
		frappe.db.commit()
		frappe.set_user(self.u1)
		with patch.object(ws, "has_manage", return_value=False):
			names = {r.workspace_name for r in frappe.get_list("Huf Workspace", fields=["workspace_name"])}
		self.assertIn("mine", names)
		self.assertNotIn("theirs", names)

	def test_delete_blocked_while_bound_then_removes_dir(self):
		w = self._ws()
		b = self._bind(w)
		with self.assertRaises(frappe.LinkExistsError):
			frappe.delete_doc("Huf Workspace", w.name, force=False, ignore_permissions=True)
		frappe.delete_doc("Workspace Binding", b.name, ignore_permissions=True)
		p = ws.site_files_path(w.name)
		open(os.path.join(p, "f.txt"), "w").close()
		ws.remove_workspace_storage(w.name, "site_files")
		self.assertFalse(os.path.exists(p))

	def test_capability_registered(self):
		from huf.permissions import CAPABILITIES, DEFAULT_ROLE_CAPABILITIES

		self.assertIn("workspace.manage", CAPABILITIES)
		self.assertIn("workspace.manage", DEFAULT_ROLE_CAPABILITIES["Huf Admin"])
		self.assertIn("workspace.manage", DEFAULT_ROLE_CAPABILITIES["Huf Manager"])
		self.assertNotIn("workspace.manage", DEFAULT_ROLE_CAPABILITIES["Huf User"])


class TestCodeExecutionIntegration(unittest.TestCase):
	"""``_prepare_shared_dir`` uses a bound workspace, falls back to legacy otherwise."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.call = unittest.mock.MagicMock(conversation="conv-ce", owner="Administrator")

	def _prep(self, mount):
		from huf.ai.tools import code_execution as ce

		with (
			patch.object(ws, "resolve_mount", return_value=mount),
			patch.object(ce.frappe.db, "get_value", return_value="agent-x"),
			patch.object(ce, "_resolve_shared_dir_limit_mb", return_value=1),
			patch.object(ce, "_seed_shared_dir"),
			patch.object(ce, "_fail_call") as fail,
		):
			return ce._prepare_shared_dir(self.call, "Administrator"), fail, ce

	def test_no_binding_keeps_legacy_dir(self):
		ctx, fail, ce = self._prep(None)
		self.assertIsNotNone(ctx)
		self.assertIsNone(ctx["mount"])
		self.assertEqual(ctx["dir"], ce._shared_dir_for_conversation("conv-ce"))
		shutil.rmtree(ctx["dir"], ignore_errors=True)

	def test_bound_site_files_uses_workspace_dir_and_lock(self):
		import tempfile

		d = tempfile.mkdtemp()
		mount = {"workspace": "tstlockws", "backing": "site_files", "mode": "rw", "size_cap_mb": 2, "path": d}
		ctx, fail, ce = self._prep(mount)
		try:
			self.assertEqual(ctx["dir"], d)
			self.assertEqual(ctx["limit_bytes"], 2 * 1024 * 1024)
			self.assertTrue(ctx["lock"])
			with self.assertRaises(ws.WorkspaceLocked):
				ws.acquire_lock("tstlockws")
		finally:
			ce._release_workspace_lock(ctx["mount"], ctx["lock"])
			shutil.rmtree(d, ignore_errors=True)

	def test_mount_denied_fails_closed(self):
		from huf.ai.tools import code_execution as ce

		with (
			patch.object(ws, "resolve_mount", side_effect=frappe.PermissionError("no")),
			patch.object(ce.frappe.db, "get_value", return_value="agent-x"),
			patch.object(ce, "_resolve_shared_dir_limit_mb", return_value=1),
			patch.object(ce, "_fail_call") as fail,
		):
			self.assertIsNone(ce._prepare_shared_dir(self.call, "Administrator"))
		fail.assert_called_once()

	def test_docker_volume_has_no_host_dir(self):
		mount = {
			"workspace": "tstv",
			"backing": "docker_volume",
			"mode": "ro",
			"size_cap_mb": 0,
			"volume": "huf-ws-tstv",
		}
		ctx, fail, ce = self._prep(mount)
		self.assertIsNone(ctx["dir"])
		self.assertIsNone(ctx["lock"])  # ro takes no lock
		self.assertEqual(ce._provider_workspace(mount), {"volume": "huf-ws-tstv", "mode": "ro"})


class TestDockerVolumeLive(unittest.TestCase):
	"""Needs a docker daemon with python:3.12-slim; skipped otherwise."""

	def test_persistent_across_runs(self):
		import subprocess

		try:
			ok = (
				subprocess.run(
					["docker", "image", "inspect", dl.DEFAULT_IMAGE], capture_output=True, timeout=15
				).returncode
				== 0
			)
		except Exception:  # noqa: BLE001
			ok = False
		if not ok:
			self.skipTest("docker or image unavailable")
		from huf.ai.runtime.providers.base import SandboxRequest

		vol = "huf-ws-livetest"
		p = dl.DockerLocalProvider(command=("sh", "-c"))
		try:
			with patch.object(
				dl,
				"_conf",
				side_effect=lambda k, d=None: {
					"huf_docker_provider_enabled": 1,
					"huf_docker_image_allowlist": [dl.DEFAULT_IMAGE],
				}.get(k, d),
			):
				ws_rw = {"volume": vol, "mode": "rw"}
				r1 = dl.DockerLocalProvider(command=("sh", "-c", "echo persisted > /workspace/f")).run(
					SandboxRequest(run_id="live1", code="", workspace=ws_rw)
				)
				self.assertEqual(r1.exit_status, "Ok", r1.stderr)
				r2 = dl.DockerLocalProvider(command=("sh", "-c", "cat /workspace/f")).run(
					SandboxRequest(run_id="live2", code="", workspace={"volume": vol, "mode": "ro"})
				)
				self.assertIn("persisted", r2.stdout)
				r3 = dl.DockerLocalProvider(command=("sh", "-c", "echo x > /workspace/g")).run(
					SandboxRequest(run_id="live3", code="", workspace={"volume": vol, "mode": "ro"})
				)
				self.assertNotEqual(r3.exit_status, "Ok")
		finally:
			subprocess.run(["docker", "volume", "rm", "-f", vol], capture_output=True)
