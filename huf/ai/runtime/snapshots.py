"""Workspace snapshots: versioned tar.gz archives with restore-as-new (T01-PR14).

``create_snapshot`` archives a ``site_files`` ``Huf Workspace`` and stores the
archive on S3-compatible storage (``ai/tools/s3`` client; bucket from the site
config key ``huf_snapshot_s3_bucket``) or, when no bucket is configured, under
``<site>/private/huf_snapshots``. The manifest (path -> size/sha256, reusing the
``workspace_dir`` hashing approach), base image and dependency manifest are
recorded on the ``Workspace Snapshot`` row.

``restore_snapshot`` ALWAYS restores into a brand new workspace (never over a
live one) through a hardened extractor: no absolute paths, ``..``, links,
device nodes/fifos, duplicate names, and caps on entries / expanded bytes.
Archive and per-file hashes are verified against the manifest.

Compression is gzip (stdlib); zstd is not available in the supported Python.
Encryption at rest is delegated to the bucket.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tarfile
import tempfile

import frappe
from frappe import _
from frappe.utils import add_days, getdate, nowdate

from huf.ai.runtime import workspaces
from huf.ai.tools.execution.workspace_dir import hash_file

SNAPSHOT_DOCTYPE = "Workspace Snapshot"
S3_BUCKET_KEY = "huf_snapshot_s3_bucket"
S3_PREFIX = "huf_snapshots"
LOCAL_SUBDIR = "huf_snapshots"
MAX_ENTRIES = 5000
MAX_EXPANDED_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
DEFAULT_RETENTION_DAYS = 30


class SnapshotError(frappe.ValidationError):
	pass


class UnsafeArchive(SnapshotError):
	pass


# ------------------------------------------------------------ manifest


def build_manifest(root: str, max_entries: int = MAX_ENTRIES, max_bytes: int = MAX_EXPANDED_BYTES):
	"""Return ``(files, dirs, skipped)``; ``files`` maps rel path -> [size, sha256].

	Symlinks and special files are never followed or archived (listed in
	``skipped``).
	"""
	files, dirs, skipped, total = {}, [], [], 0
	for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
		rel_dir = os.path.relpath(dirpath, root)
		for d in list(dirnames):
			full = os.path.join(dirpath, d)
			rel = os.path.normpath(os.path.join(rel_dir, d)) if rel_dir != "." else d
			if os.path.islink(full):
				skipped.append(rel)
				dirnames.remove(d)
			else:
				dirs.append(rel)
		for name in filenames:
			full = os.path.join(dirpath, name)
			rel = os.path.normpath(os.path.join(rel_dir, name)) if rel_dir != "." else name
			if os.path.islink(full) or not os.path.isfile(full):
				skipped.append(rel)
				continue
			size, digest = hash_file(full)
			total += size
			if len(files) + len(dirs) >= max_entries:
				raise SnapshotError(_("Workspace has too many entries to snapshot"))
			if total > max_bytes:
				raise SnapshotError(_("Workspace is too large to snapshot"))
			files[rel] = [size, digest]
	return files, sorted(dirs), sorted(skipped)


def manifest_digest(files: dict) -> str:
	return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ------------------------------------------------------------ archive


def write_archive(root: str, files: dict, dirs: list, dest: str) -> None:
	with tarfile.open(dest, "w:gz") as tf:
		for d in dirs:
			info = tarfile.TarInfo(d)
			info.type, info.mode = tarfile.DIRTYPE, 0o755
			tf.addfile(info)
		for rel in sorted(files):
			info = tarfile.TarInfo(rel)
			info.size, info.mode = files[rel][0], 0o644
			with open(os.path.join(root, rel), "rb") as fh:
				tf.addfile(info, fh)


def _check_member_name(name: str) -> str:
	if not name or "\x00" in name or "\\" in name or name.startswith("/") or os.path.isabs(name):
		raise UnsafeArchive(_("Unsafe path in archive: {0}").format(name))
	norm = os.path.normpath(name)
	if norm in (".", "..") or norm.startswith("../") or ".." in norm.split("/"):
		raise UnsafeArchive(_("Unsafe path in archive: {0}").format(name))
	return norm


def safe_extract(
	archive_path: str,
	dest: str,
	max_entries: int = MAX_ENTRIES,
	max_bytes: int = MAX_EXPANDED_BYTES,
) -> dict:
	"""Extract regular files/dirs only into ``dest``; return ``{rel: [size, sha256]}``.

	Members are streamed (never ``extractall``); the declared size is capped and
	the actual bytes written are counted, so a lying header cannot bypass caps.
	"""
	dest = os.path.realpath(dest)
	os.makedirs(dest, exist_ok=True)
	extracted, seen, total = {}, set(), 0
	try:
		tf = tarfile.open(archive_path, "r:gz")
	except (tarfile.TarError, OSError, EOFError) as e:
		raise UnsafeArchive(_("Unreadable archive: {0}").format(e)) from e
	with tf:
		try:
			for count, member in enumerate(tf, 1):
				if count > max_entries:
					raise UnsafeArchive(_("Archive has too many entries"))
				norm = _check_member_name(member.name)
				if norm in seen:
					raise UnsafeArchive(_("Duplicate entry in archive: {0}").format(norm))
				seen.add(norm)
				if not (member.isreg() or member.isdir()):
					raise UnsafeArchive(_("Disallowed entry type in archive: {0}").format(norm))
				target = os.path.realpath(os.path.join(dest, norm))
				if os.path.commonpath([dest, target]) != dest or target == dest:
					raise UnsafeArchive(_("Archive entry escapes destination: {0}").format(norm))
				if member.isdir():
					os.makedirs(target, exist_ok=True)
					continue
				if member.size < 0 or total + member.size > max_bytes:
					raise UnsafeArchive(_("Archive expands beyond the size cap"))
				os.makedirs(os.path.dirname(target), exist_ok=True)
				if os.path.lexists(target) and (os.path.islink(target) or os.path.isdir(target)):
					raise UnsafeArchive(_("Archive entry collides with existing path: {0}").format(norm))
				h, written = hashlib.sha256(), 0
				src = tf.extractfile(member)
				fd = os.open(
					target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644
				)
				with os.fdopen(fd, "wb") as out:
					for chunk in iter(lambda: src.read(1024 * 1024), b""):
						written += len(chunk)
						if total + written > max_bytes:
							raise UnsafeArchive(_("Archive expands beyond the size cap"))
						h.update(chunk)
						out.write(chunk)
				total += written
				extracted[norm] = [written, h.hexdigest()]
		except (tarfile.TarError, EOFError, OSError) as e:
			if isinstance(e, FileExistsError):
				raise UnsafeArchive(_("Archive entry collides with existing path")) from e
			raise UnsafeArchive(_("Corrupt archive: {0}").format(e)) from e
	return extracted


# ------------------------------------------------------------ storage


def _bucket() -> str | None:
	return frappe.conf.get(S3_BUCKET_KEY) or None


def _local_dir(create: bool = True) -> str:
	from frappe.utils import get_files_path

	path = os.path.join(get_files_path(is_private=True), LOCAL_SUBDIR)
	if create:
		os.makedirs(path, exist_ok=True)
	return path


def _local_path(ref: str) -> str:
	base = os.path.realpath(_local_dir(False))
	path = os.path.realpath(os.path.join(base, ref))
	if os.path.dirname(path) != base:
		raise SnapshotError(_("Invalid snapshot archive reference"))
	return path


def _store_archive(workspace: str, version: int, local_file: str) -> tuple[str, str]:
	name = f"{workspaces._safe_id(workspace)}-v{version}.tar.gz"
	bucket = _bucket()
	if bucket:
		from huf.ai.tools import s3

		key = f"{S3_PREFIX}/{frappe.local.site}/{name}"
		s3.upload_file(s3.get_s3_client(), bucket, key, local_file)
		return "s3", f"s3://{bucket}/{key}"
	shutil.copyfile(local_file, os.path.join(_local_dir(), name))
	return "site_files", name


def _fetch_archive(snap, dest: str) -> None:
	if snap.storage == "s3":
		from huf.ai.tools import s3

		if not (snap.archive_ref or "").startswith("s3://"):
			raise SnapshotError(_("Invalid snapshot archive reference"))
		bucket, _sep, key = snap.archive_ref[5:].partition("/")
		s3.download_to_file(s3.get_s3_client(), bucket, key, dest, MAX_ARCHIVE_BYTES)
	else:
		shutil.copyfile(_local_path(snap.archive_ref), dest)


def delete_archive(snap) -> None:
	"""Best-effort removal of the stored archive (called on row delete)."""
	try:
		if snap.storage == "s3" and (snap.archive_ref or "").startswith("s3://"):
			from huf.ai.tools import s3

			bucket, _sep, key = snap.archive_ref[5:].partition("/")
			s3.delete_object(s3.get_s3_client(), bucket, key)
		elif snap.storage == "site_files" and snap.archive_ref:
			path = _local_path(snap.archive_ref)
			if os.path.isfile(path):
				os.remove(path)
	except Exception:  # noqa: BLE001
		frappe.log_error(title="Workspace Snapshot", message=f"archive removal failed for {snap.name}")


# ------------------------------------------------------------ public API


def _require_workspace_access(workspace: str, user: str | None = None):
	user = user or frappe.session.user
	ws = frappe.db.get_value(
		workspaces.WORKSPACE_DOCTYPE,
		workspace,
		["name", "backing", "owner_user", "disabled", "base_image", "dependency_manifest"],
		as_dict=True,
	)
	if not ws:
		raise SnapshotError(_("Workspace {0} not found").format(workspace))
	if not workspaces._owner_ok(ws.owner_user, user):
		raise frappe.PermissionError(_("Workspace {0} belongs to another user").format(workspace))
	return ws, user


def create_snapshot(workspace: str, retention_days: int | None = None, user: str | None = None):
	"""Archive ``workspace`` into a new versioned ``Workspace Snapshot`` row."""
	ws, user = _require_workspace_access(workspace, user)
	if ws.disabled:
		raise SnapshotError(_("Workspace {0} is disabled").format(workspace))
	if ws.backing != "site_files":
		raise SnapshotError(_("Only site_files workspaces can be snapshotted"))
	root = workspaces.site_files_path(workspace, create=False)
	if not os.path.isdir(root):
		raise SnapshotError(_("Workspace {0} has no data to snapshot").format(workspace))
	retention = DEFAULT_RETENTION_DAYS if retention_days is None else max(0, int(retention_days))
	files, dirs, skipped = build_manifest(root)
	with tempfile.TemporaryDirectory(prefix="huf-snap-") as tmp:
		local = os.path.join(tmp, "a.tar.gz")
		write_archive(root, files, dirs, local)
		size, sha = hash_file(local)
		if size > MAX_ARCHIVE_BYTES:
			raise SnapshotError(_("Archive exceeds the size cap"))
		version = (
			frappe.db.sql(
				"select coalesce(max(version), 0) from `tabWorkspace Snapshot` where workspace=%s for update",
				workspace,
			)[0][0]
			+ 1
		)
		storage, ref = _store_archive(workspace, version, local)
	doc = frappe.get_doc(
		{
			"doctype": SNAPSHOT_DOCTYPE,
			"workspace": workspace,
			"version": version,
			"status": "Ready",
			"storage": storage,
			"archive_ref": ref,
			"archive_sha256": sha,
			"size": size,
			"file_count": len(files),
			"base_image": ws.base_image,
			"dependency_manifest": ws.dependency_manifest,
			"manifest": json.dumps({"files": files, "dirs": dirs, "skipped": skipped}),
			"manifest_sha256": manifest_digest(files),
			"retention_days": retention,
			"expires_on": add_days(nowdate(), retention) if retention else None,
			"created_by": user,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def restore_snapshot(snapshot: str, workspace_name: str | None = None, user: str | None = None):
	"""Restore ``snapshot`` into a NEW ``site_files`` workspace owned by ``user``."""
	snap = frappe.get_doc(SNAPSHOT_DOCTYPE, snapshot)
	_ws, user = _require_workspace_access(snap.workspace, user)
	if snap.status != "Ready":
		raise SnapshotError(_("Snapshot {0} is not ready").format(snapshot))
	manifest = json.loads(snap.manifest or "{}")
	files = manifest.get("files") or {}
	if manifest_digest(files) != snap.manifest_sha256:
		raise SnapshotError(_("Snapshot manifest failed integrity check"))
	with tempfile.TemporaryDirectory(prefix="huf-restore-") as tmp:
		archive = os.path.join(tmp, "a.tar.gz")
		_fetch_archive(snap, archive)
		if hash_file(archive)[1] != snap.archive_sha256:
			raise SnapshotError(_("Snapshot archive failed integrity check"))
		stage = os.path.join(tmp, "stage")
		extracted = safe_extract(archive, stage, max_entries=MAX_ENTRIES, max_bytes=MAX_EXPANDED_BYTES)
		if extracted != {k: list(v) for k, v in files.items()}:
			raise SnapshotError(_("Snapshot contents do not match its manifest"))
		new = frappe.get_doc(
			{
				"doctype": workspaces.WORKSPACE_DOCTYPE,
				"workspace_name": workspace_name
				or f"{frappe.db.get_value(workspaces.WORKSPACE_DOCTYPE, snap.workspace, 'workspace_name')} (restored v{snap.version})",
				"backing": "site_files",
				"owner_user": user,
				"base_image": snap.base_image,
				"dependency_manifest": snap.dependency_manifest,
			}
		)
		new.insert(ignore_permissions=True)
		dest = workspaces.site_files_path(new.name, create=False)
		shutil.rmtree(dest, ignore_errors=True)
		shutil.move(stage, dest)
	return new


def purge_expired_snapshots() -> int:
	"""Daily job: delete snapshots whose ``expires_on`` has passed."""
	today, n = getdate(nowdate()), 0
	for name in frappe.get_all(
		SNAPSHOT_DOCTYPE,
		filters=[["expires_on", "is", "set"], ["expires_on", "<", today]],
		pluck="name",
		ignore_permissions=True,
	):
		frappe.delete_doc(SNAPSHOT_DOCTYPE, name, ignore_permissions=True, force=True)
		n += 1
	return n


@frappe.whitelist(methods=["POST"])
def create_snapshot_api(workspace: str, retention_days: int | None = None, background: int = 0):
	_require_workspace_access(workspace)
	if int(background):
		frappe.enqueue(
			"huf.ai.runtime.snapshots.create_snapshot",
			queue="long",
			workspace=workspace,
			retention_days=retention_days,
			user=frappe.session.user,
		)
		return {"queued": True}
	return create_snapshot(workspace, retention_days).as_dict()


@frappe.whitelist(methods=["POST"])
def restore_snapshot_api(snapshot: str, workspace_name: str | None = None):
	return {"workspace": restore_snapshot(snapshot, workspace_name).name}
