# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Bounded, symlink-safe reads of an installed app's ``skills/`` folder.

The rules are the ones Frappe v16.64 applies when it serves the same folder
(``frappe/mcp/skill_files.py``): no symlink is followed at any level, hidden names and anything
that is not a regular file or a directory are ignored, and every path component is opened with
``O_NOFOLLOW`` relative to its parent directory descriptor so a swap between the check and the read
cannot redirect it. Nothing here executes or imports app code.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from dataclasses import dataclass, field

MAX_FILE_BYTES = 256 * 1024  # larger files are not stored (same cap as imported skill files)
MAX_FILES = 512
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_PATH_CHARS = 140  # Skill File.file_path is a Data field
MAX_DEPTH = 12
MAX_FINGERPRINT_ENTRIES = 50000
MAX_SKILL_DIRS = 1000  # skill folders read from one app
MAX_BUNDLE_ENTRIES = 5000  # entries (files, folders, hidden, links) looked at in one skill folder

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_GONE = (errno.ENOENT, errno.ENOTDIR)  # also what O_DIRECTORY|O_NOFOLLOW says for a symlink


@dataclass
class Bundle:
	"""One skill directory read from disk."""

	name: str
	skill_md: str | None = None
	files: list[tuple[str, str]] = field(default_factory=list)  # (relative path, text), no SKILL.md
	skipped: list[str] = field(default_factory=list)  # files left out that the app does ship
	ignored: list[str] = field(default_factory=list)  # symlinks, hidden and special entries
	error: str | None = None  # a problem that makes the whole skill unusable
	# A folder with no SKILL.md of its own that holds skills in sub-folders (Frappe serves
	# ``skills/<group>/<name>/SKILL.md``). It is a container, not a broken skill.
	container: bool = False
	nested_skill: bool = False
	root_entry: bool = False


def open_root(path: str) -> tuple[int | None, str | None]:
	"""Open the skills folder. Returns (fd, None), (None, None) when absent or (None, refusal)."""
	try:
		return os.open(path, _DIR_FLAGS), None
	except OSError as error:
		if error.errno in _GONE or error.errno == errno.ELOOP:
			# O_DIRECTORY|O_NOFOLLOW reports a symlink as ENOTDIR, so look at what is really there.
			try:
				mode = os.lstat(path).st_mode
			except OSError:
				return None, None  # nothing there
			if stat.S_ISLNK(mode):
				return None, "the skills folder is a symlink"
			return None, "the skills path is not a folder"
		return None, f"the skills folder cannot be opened ({error.strerror})"


def list_skill_dirs(root_fd: int) -> tuple[list[str], list[str]]:
	"""Names of the skill directories directly under the root, plus notes about entries refused."""
	names, notes = [], []
	for name in sorted(os.listdir(root_fd)):
		if name.startswith("."):
			continue
		if len(names) >= MAX_SKILL_DIRS:
			notes.append(f"{name}: more than {MAX_SKILL_DIRS} skill folders, the rest are not read")
			break
		try:
			mode = os.stat(name, dir_fd=root_fd, follow_symlinks=False).st_mode
		except OSError:
			continue
		if stat.S_ISDIR(mode):
			names.append(name)
		elif stat.S_ISLNK(mode):
			notes.append(f"{name}: a symlink is not read")
	return names, notes


def _read_text(dir_fd: int, name: str, limit: int) -> tuple[str | None, str | None]:
	"""Read one regular file. Returns (text, None) or (None, why it was not read)."""
	try:
		fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
	except OSError as error:
		return None, f"cannot be opened ({error.strerror})"
	with os.fdopen(fd, "rb") as handle:
		if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
			return None, "is not a regular file"
		data = handle.read(limit + 1)
	if len(data) > limit:
		return None, f"is over the {limit // 1024} KB limit"
	if b"\x00" in data:
		return None, "is binary"
	try:
		return data.decode("utf-8"), None
	except UnicodeDecodeError:
		return None, "is not UTF-8 text"


class _Walk:
	def __init__(self, bundle: Bundle, total_limit: int) -> None:
		self.bundle = bundle
		self.total_limit = total_limit
		self.count = 0
		self.total = 0
		self.entries = 0

	def run(self, dir_fd: int, parts: tuple[str, ...], depth: int) -> None:
		bundle = self.bundle
		for entry in sorted(os.listdir(dir_fd)):
			if bundle.error:
				return
			self.entries += 1
			if self.entries > MAX_BUNDLE_ENTRIES:
				bundle.error = f"it has more than {MAX_BUNDLE_ENTRIES} entries"
				return
			rel = "/".join((*parts, entry))
			if entry == "SKILL.md" and not parts:
				bundle.root_entry = True
			if entry.startswith("."):
				bundle.ignored.append(f"{rel}: hidden")
				continue
			try:
				info = os.stat(entry, dir_fd=dir_fd, follow_symlinks=False)
			except OSError:
				bundle.ignored.append(f"{rel}: vanished while reading")
				continue
			if stat.S_ISLNK(info.st_mode):
				bundle.ignored.append(f"{rel}: symlink")
			elif stat.S_ISDIR(info.st_mode):
				self._directory(dir_fd, entry, parts, depth, rel)
			elif stat.S_ISREG(info.st_mode):
				self._file(dir_fd, entry, rel, info.st_size)
			else:
				bundle.ignored.append(f"{rel}: not a regular file")

	def _directory(self, dir_fd: int, entry: str, parts: tuple[str, ...], depth: int, rel: str) -> None:
		if depth >= MAX_DEPTH:
			self.bundle.error = f"{rel} is nested more than {MAX_DEPTH} folders deep"
			return
		try:
			child = os.open(entry, _DIR_FLAGS, dir_fd=dir_fd)
		except OSError:
			self.bundle.ignored.append(f"{rel}: folder could not be opened")
			return
		try:
			self.run(child, (*parts, entry), depth + 1)
		finally:
			os.close(child)

	def _file(self, dir_fd: int, entry: str, rel: str, size: int) -> None:
		bundle = self.bundle
		if entry == "SKILL.md" and rel != "SKILL.md":
			self.bundle.nested_skill = True
		self.count += 1
		self.total += size
		if self.count > MAX_FILES:
			bundle.error = f"it has more than {MAX_FILES} files"
			return
		if self.total > self.total_limit:
			bundle.error = f"its files add up to more than {self.total_limit // 1024} KB"
			return
		if rel == "SKILL.md":
			text, why = _read_text(dir_fd, entry, MAX_FILE_BYTES)
			if text is None:
				bundle.error = f"SKILL.md {why}"
			else:
				bundle.skill_md = text
			return
		if len(rel) > MAX_PATH_CHARS:
			bundle.skipped.append(f"{rel[:60]}...: path is over {MAX_PATH_CHARS} characters")
			return
		text, why = _read_text(dir_fd, entry, MAX_FILE_BYTES)
		if text is None:
			bundle.skipped.append(f"{rel}: {why}")
		else:
			bundle.files.append((rel, text))


def read_bundle(root_fd: int, name: str, total_limit: int = MAX_TOTAL_BYTES) -> Bundle:
	"""Read the skill directory ``name`` under ``root_fd``."""
	bundle = Bundle(name=name)
	try:
		skill_fd = os.open(name, _DIR_FLAGS, dir_fd=root_fd)
	except OSError as error:
		bundle.error = "it is a symlink" if error.errno == errno.ELOOP else "it cannot be opened"
		return bundle
	try:
		_Walk(bundle, min(total_limit, MAX_TOTAL_BYTES)).run(skill_fd, (), 0)
	finally:
		os.close(skill_fd)
	if not bundle.error and bundle.skill_md is None:
		if bundle.nested_skill and not bundle.root_entry:
			bundle.container = True
		else:
			bundle.error = "it has no readable SKILL.md"
	return bundle


def tree_fingerprint(root_fd: int) -> str | None:
	"""Digest of every entry's (relative path, kind, size, mtime_ns); symlinks are never followed.

	Hidden and unreadable entries count too, so any change under the folder triggers a rescan.
	Returns None when the tree is too big to cover completely: a digest that is blind to the
	entries past the budget would let their edits go unseen, so such a tree is never cached.
	"""
	digest = hashlib.sha256()
	budget = [MAX_FINGERPRINT_ENTRIES]
	truncated: list[bool] = []

	def visit(dir_fd: int, prefix: str, depth: int) -> None:
		for entry in sorted(os.listdir(dir_fd)):
			if budget[0] <= 0:
				truncated.append(True)
				return
			budget[0] -= 1
			rel = f"{prefix}{entry}"
			try:
				info = os.stat(entry, dir_fd=dir_fd, follow_symlinks=False)
			except OSError:
				digest.update(f"{rel}\0gone\n".encode())
				continue
			kind = "l" if stat.S_ISLNK(info.st_mode) else "d" if stat.S_ISDIR(info.st_mode) else "f"
			digest.update(f"{rel}\0{kind}\0{info.st_size}\0{info.st_mtime_ns}\n".encode())
			if kind == "d" and depth < MAX_DEPTH:
				try:
					child = os.open(entry, _DIR_FLAGS, dir_fd=dir_fd)
				except OSError:
					continue
				try:
					visit(child, f"{rel}/", depth + 1)
				finally:
					os.close(child)

	visit(root_fd, "", 0)
	return None if truncated else digest.hexdigest()
