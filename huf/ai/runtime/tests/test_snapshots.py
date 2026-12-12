"""Workspace snapshot tests (T01-PR14): pure malicious-archive suite + bench integration."""

import io
import os
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import frappe

from huf.ai.runtime import snapshots as sn
from huf.ai.runtime import workspaces as ws


def _tar(path, entries):
	"""entries: list of (name, kind, data/target)."""
	with tarfile.open(path, "w:gz") as tf:
		for name, kind, data in entries:
			info = tarfile.TarInfo(name)
			if kind == "file":
				info.size = len(data)
				tf.addfile(info, io.BytesIO(data))
			elif kind == "dir":
				info.type = tarfile.DIRTYPE
				tf.addfile(info)
			elif kind == "symlink":
				info.type, info.linkname = tarfile.SYMTYPE, data
				tf.addfile(info)
			elif kind == "hardlink":
				info.type, info.linkname = tarfile.LNKTYPE, data
				tf.addfile(info)
			elif kind == "device":
				info.type = tarfile.CHRTYPE
				tf.addfile(info)
			elif kind == "fifo":
				info.type = tarfile.FIFOTYPE
				tf.addfile(info)


class TestSafeExtract(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.mkdtemp()
		self.archive = os.path.join(self.tmp, "a.tar.gz")
		self.dest = os.path.join(self.tmp, "out")

	def tearDown(self):
		shutil.rmtree(self.tmp, ignore_errors=True)

	def _bad(self, entries, **kw):
		_tar(self.archive, entries)
		with self.assertRaises(sn.UnsafeArchive):
			sn.safe_extract(self.archive, self.dest, **kw)

	def test_good_archive(self):
		_tar(self.archive, [("d", "dir", None), ("d/a.txt", "file", b"hi"), ("b", "file", b"x")])
		out = sn.safe_extract(self.archive, self.dest)
		self.assertEqual(set(out), {"d/a.txt", "b"})
		self.assertEqual(open(os.path.join(self.dest, "d/a.txt"), "rb").read(), b"hi")

	def test_rejects_absolute(self):
		self._bad([("/etc/evil", "file", b"x")])

	def test_rejects_traversal(self):
		self._bad([("../evil", "file", b"x")])
		self._bad([("a/../../evil", "file", b"x")])

	def test_rejects_backslash_and_nul(self):
		self._bad([("a\\b", "file", b"x")])

	def test_rejects_symlink(self):
		self._bad([("l", "symlink", "/etc/passwd")])

	def test_rejects_symlink_then_write_through(self):
		self._bad([("l", "symlink", "/tmp"), ("l/pwn", "file", b"x")])

	def test_rejects_hardlink_device_fifo(self):
		self._bad([("h", "hardlink", "/etc/passwd")])
		self._bad([("dev", "device", None)])
		self._bad([("ff", "fifo", None)])

	def test_rejects_duplicates(self):
		self._bad([("a", "file", b"1"), ("a", "file", b"2")])

	def test_entry_cap(self):
		self._bad([(f"f{i}", "file", b"") for i in range(5)], max_entries=3)

	def test_expansion_cap_zip_bomb(self):
		self._bad([("big", "file", b"0" * 10_000)], max_bytes=100)

	def test_not_an_archive(self):
		with open(self.archive, "wb") as fh:
			fh.write(b"not a tar")
		with self.assertRaises(sn.UnsafeArchive):
			sn.safe_extract(self.archive, self.dest)
		self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil")))

	def test_nothing_written_outside_dest(self):
		_tar(self.archive, [("../outside", "file", b"x")])
		with self.assertRaises(sn.UnsafeArchive):
			sn.safe_extract(self.archive, self.dest)
		self.assertFalse(os.path.exists(os.path.join(self.tmp, "outside")))


class TestManifest(unittest.TestCase):
	def test_manifest_skips_symlinks(self):
		root = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, root, True)
		os.makedirs(os.path.join(root, "sub"))
		open(os.path.join(root, "sub", "a"), "w").write("a")
		os.symlink("/etc/passwd", os.path.join(root, "link"))
		files, dirs, skipped = sn.build_manifest(root)
		self.assertEqual(list(files), ["sub/a"])
		self.assertEqual(dirs, ["sub"])
		self.assertEqual(skipped, ["link"])

	def test_entry_cap(self):
		root = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, root, True)
		for i in range(4):
			open(os.path.join(root, f"f{i}"), "w").write("x")
		with self.assertRaises(sn.SnapshotError):
			sn.build_manifest(root, max_entries=3)


class TestSnapshotIntegration(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		cls.u1, cls.u2 = "t-snap-1@example.com", "t-snap-2@example.com"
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
		for dt, name in reversed(cls.created):
			try:
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
			except Exception:  # noqa: BLE001
				pass
		frappe.db.commit()

	def _workspace(self, owner=None):
		w = frappe.get_doc(
			{
				"doctype": "Huf Workspace",
				"workspace_name": "snap-ws",
				"backing": "site_files",
				"owner_user": owner or self.u1,
				"base_image": "python:3.12-slim",
				"dependency_manifest": '{"pip": ["requests"]}',
			}
		).insert(ignore_permissions=True)
		self.created.append(("Huf Workspace", w.name))
		root = ws.site_files_path(w.name)
		os.makedirs(os.path.join(root, "sub"), exist_ok=True)
		open(os.path.join(root, "a.txt"), "w").write("alpha")
		open(os.path.join(root, "sub", "b.txt"), "w").write("beta")
		return w

	def _snap(self, w, **kw):
		s = sn.create_snapshot(w.name, user=self.u1, **kw)
		self.created.append((sn.SNAPSHOT_DOCTYPE, s.name))
		return s

	def test_round_trip_local_storage(self):
		w = self._workspace()
		s = self._snap(w)
		self.assertEqual((s.version, s.storage, s.file_count), (1, "site_files", 2))
		self.assertEqual(s.base_image, "python:3.12-slim")
		# mutate the live workspace; restore must give the original content in a NEW workspace
		open(os.path.join(ws.site_files_path(w.name), "a.txt"), "w").write("CHANGED")
		new = sn.restore_snapshot(s.name, user=self.u1)
		self.created.append(("Huf Workspace", new.name))
		self.assertNotEqual(new.name, w.name)
		self.assertEqual(new.owner_user, self.u1)
		self.assertEqual(new.base_image, "python:3.12-slim")
		root = ws.site_files_path(new.name, create=False)
		self.assertEqual(open(os.path.join(root, "a.txt")).read(), "alpha")
		self.assertEqual(open(os.path.join(root, "sub", "b.txt")).read(), "beta")
		# live workspace untouched by restore
		self.assertEqual(open(os.path.join(ws.site_files_path(w.name), "a.txt")).read(), "CHANGED")

	def test_versions_increment(self):
		w = self._workspace()
		self.assertEqual([self._snap(w).version, self._snap(w).version], [1, 2])

	def test_other_user_denied(self):
		w = self._workspace()
		with self.assertRaises(frappe.PermissionError):
			sn.create_snapshot(w.name, user=self.u2)
		s = self._snap(w)
		with self.assertRaises(frappe.PermissionError):
			sn.restore_snapshot(s.name, user=self.u2)

	def test_doc_permission_isolation(self):
		w = self._workspace()
		s = self._snap(w)
		self.assertTrue(frappe.has_permission(sn.SNAPSHOT_DOCTYPE, "read", doc=s.name, user=self.u1))
		self.assertFalse(frappe.has_permission(sn.SNAPSHOT_DOCTYPE, "read", doc=s.name, user=self.u2))

	def test_tampered_archive_rejected(self):
		w = self._workspace()
		s = self._snap(w)
		path = sn._local_path(s.archive_ref)
		_tar(path, [("a.txt", "file", b"evil")])
		with self.assertRaises(sn.SnapshotError):
			sn.restore_snapshot(s.name, user=self.u1)

	def test_tampered_manifest_rejected(self):
		w = self._workspace()
		s = self._snap(w)
		frappe.db.set_value(sn.SNAPSHOT_DOCTYPE, s.name, "manifest", '{"files": {"x": [1, "y"]}}')
		with self.assertRaises(sn.SnapshotError):
			sn.restore_snapshot(s.name, user=self.u1)

	def test_malicious_archive_matching_hash_still_rejected(self):
		w = self._workspace()
		s = self._snap(w)
		path = sn._local_path(s.archive_ref)
		_tar(path, [("../../evil", "file", b"x")])
		frappe.db.set_value(sn.SNAPSHOT_DOCTYPE, s.name, "archive_sha256", sn.hash_file(path)[1])
		with self.assertRaises(sn.UnsafeArchive):
			sn.restore_snapshot(s.name, user=self.u1)

	def test_non_site_files_backing_rejected(self):
		w = frappe.get_doc(
			{
				"doctype": "Huf Workspace",
				"workspace_name": "v",
				"backing": "docker_volume",
				"owner_user": self.u1,
			}
		).insert(ignore_permissions=True)
		self.created.append(("Huf Workspace", w.name))
		with self.assertRaises(sn.SnapshotError):
			sn.create_snapshot(w.name, user=self.u1)

	def test_symlinks_not_archived(self):
		w = self._workspace()
		os.symlink("/etc/passwd", os.path.join(ws.site_files_path(w.name), "lnk"))
		s = self._snap(w)
		self.assertEqual(s.file_count, 2)
		self.assertIn("lnk", frappe.parse_json(s.manifest)["skipped"])

	def test_retention_purge(self):
		w = self._workspace()
		s = self._snap(w, retention_days=1)
		keep = self._snap(w, retention_days=0)
		self.assertIsNone(frappe.db.get_value(sn.SNAPSHOT_DOCTYPE, keep.name, "expires_on"))
		frappe.db.set_value(sn.SNAPSHOT_DOCTYPE, s.name, "expires_on", "2000-01-01")
		path = sn._local_path(s.archive_ref)
		sn.purge_expired_snapshots()
		self.assertFalse(frappe.db.exists(sn.SNAPSHOT_DOCTYPE, s.name))
		self.assertFalse(os.path.exists(path))
		self.assertTrue(frappe.db.exists(sn.SNAPSHOT_DOCTYPE, keep.name))

	def test_s3_storage_round_trip(self):
		store = {}

		class FakeClient:
			def upload_file(self, path, bucket, key):
				store[(bucket, key)] = open(path, "rb").read()

			def get_object(self, Bucket, Key):
				data = store[(Bucket, Key)]
				return {"ContentLength": len(data), "Body": io.BytesIO(data)}

			def delete_object(self, Bucket, Key):
				store.pop((Bucket, Key), None)

		w = self._workspace()
		with (
			patch.object(sn, "_bucket", return_value="bkt"),
			patch("huf.ai.tools.s3.get_s3_client", return_value=FakeClient()),
		):
			s = self._snap(w)
			self.assertEqual(s.storage, "s3")
			self.assertTrue(s.archive_ref.startswith("s3://bkt/"))
			self.assertEqual(len(store), 1)
			new = sn.restore_snapshot(s.name, user=self.u1)
			self.created.append(("Huf Workspace", new.name))
			self.assertEqual(
				open(os.path.join(ws.site_files_path(new.name, create=False), "a.txt")).read(), "alpha"
			)
			frappe.delete_doc(sn.SNAPSHOT_DOCTYPE, s.name, force=True, ignore_permissions=True)
			self.assertEqual(store, {})
