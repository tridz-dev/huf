# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Keep LlamaIndex's bundled NLTK data off hardlinked package files.

Some environments install the Python env in a way that hardlinks package
files from a shared cache (e.g. `uv`'s default link mode). `llama_index.core`
bundles NLTK corpora under its own `_static/nltk_cache` and loads them via
`nltk.data`. Newer `nltk` releases ship a hardened `pathsec.open` that refuses
to open any file with `st_nlink > 1`, since an in-root hardlink could
otherwise point at an attacker-controlled inode outside the sandbox root
(CWE-59). That check is legitimate and we don't want to weaken it — but a
benign packaging hardlink then makes every Knowledge Source indexing attempt
fail with `Security Violation [pathsec.open]: refusing multiply-linked file`.

`ensure_writable_nltk_data()` makes indexing environment-agnostic instead of
disabling the check: it copies LlamaIndex's bundled NLTK data (a real
`shutil.copy`, which always creates a fresh inode with `st_nlink == 1`) into a
private, per-site directory the first time it's needed.

Crucially, the fix must be visible to `llama_index.core.utils.GlobalsHelper`,
which is the thing that actually loads stopwords/punkt during chunking
(`SentenceSplitter` -> `globals_helper.stopwords`/`.punkt_tokenizer`).
`GlobalsHelper.wait_for_nltk_check()` does not consult `nltk.data.path` at
all for its own lookup: it resolves a single `_nltk_data_dir` (the `NLTK_DATA`
env var if set, else its bundled `_static/nltk_cache`) and calls
`nltk.data.find(..., paths=[self._nltk_data_dir])` with that *explicit*,
narrowed search path -- so merely prepending to `nltk.data.path` (which is
what a plain `nltk.corpus.stopwords.words()` call consults) never reaches
this lookup, and the hardlinked file is still what gets opened. Setting the
`NLTK_DATA` environment variable is what actually redirects it, so we set
that (in addition to `nltk.data.path`, for any other caller that does honor
it) before `GlobalsHelper` is ever touched.
"""

import os
import shutil

import frappe

_DONE = False


def ensure_writable_nltk_data() -> None:
	"""Idempotently make sure NLTK loads data from a non-hardlinked copy.

	Safe to call repeatedly and safe to fail: any error is logged and
	swallowed so a packaging/environment quirk here never blocks Knowledge
	Source indexing outright (the caller falls through to the normal
	LlamaIndex/NLTK error handling if the underlying files turn out to be
	unreadable for some other reason).

	`_DONE` is only set once the setup has actually finished. This module is
	imported at package import time, which can happen before a site is
	initialised (e.g. a worker or console preloading `huf.ai`). Marking it done
	on that failure would leave the whole process on the hardlinked files, so
	callers that run inside a site context (the chunker) call this again.
	"""
	global _DONE
	if _DONE:
		return

	try:
		import nltk
	except ImportError:
		_DONE = True
		return

	if not isinstance(getattr(frappe.local, "site", None), str) or not frappe.local.site:
		# The private copy lives under the site; retry once a site is set. A stubbed frappe
		# (unit tests) has no real site, so nothing is copied into the working directory.
		return

	try:
		bundled_root = _find_bundled_nltk_cache()
		if bundled_root is None or not _has_multiply_linked_file(bundled_root):
			# Nothing to work around in this environment.
			_DONE = True
			return

		# Absolute: get_site_path() is relative to the sites dir (the CWD).
		private_root = os.path.abspath(frappe.utils.get_site_path("private", "files", "nltk_data"))
		if not _is_populated(private_root, bundled_root):
			shutil.rmtree(private_root, ignore_errors=True)
			shutil.copytree(bundled_root, private_root, copy_function=shutil.copy)
		# NLTK refuses data that group/world can write, so make the copy owner-only.
		# Idempotent: also repairs a copy made by an earlier version.
		_make_owner_only(private_root)

		# Must come before any GlobalsHelper access (its lookup ignores
		# nltk.data.path and only honors this env var or its own bundled dir).
		os.environ["NLTK_DATA"] = private_root

		if private_root not in nltk.data.path:
			nltk.data.path.insert(0, private_root)
		_DONE = True
	except Exception:
		frappe.log_error(
			title="Knowledge NLTK Data Setup Error",
			message=frappe.get_traceback(),
		)


def _find_bundled_nltk_cache():
	"""Return the path to `llama_index.core`'s bundled `_static/nltk_cache`, if any."""
	try:
		import llama_index.core as llama_index_core
	except ImportError:
		return None

	import os

	candidate = os.path.join(os.path.dirname(llama_index_core.__file__), "_static", "nltk_cache")
	return candidate if os.path.isdir(candidate) else None


def _make_owner_only(root) -> None:
	"""Strip group/world access from `root` and everything under it (dirs 0700, files 0600)."""
	import os

	os.chmod(root, 0o700)
	for dirpath, dirnames, filenames in os.walk(root):
		for name in dirnames:
			os.chmod(os.path.join(dirpath, name), 0o700)
		for name in filenames:
			os.chmod(os.path.join(dirpath, name), 0o600)


def _has_multiply_linked_file(root) -> bool:
	"""True if any regular file under `root` has more than one hardlink."""
	import os

	for dirpath, _dirnames, filenames in os.walk(root):
		for filename in filenames:
			try:
				if os.stat(os.path.join(dirpath, filename)).st_nlink > 1:
					return True
			except OSError:
				continue
	return False


def _strip_group_other_write(root) -> None:
	"""chmod go-w the whole tree.

	`shutil.copy` preserves the source mode, and LlamaIndex's bundled corpora
	are 0664 on umask-002 hosts. NLTK's pathsec refuses to load data that is
	writable by other accounts ("Resource 'stopwords' not found ... Refused,
	writable by other accounts"), so the private copy must not be.
	"""
	import os
	import stat

	for dirpath, dirnames, filenames in os.walk(root):
		for name in [*dirnames, *filenames]:
			path = os.path.join(dirpath, name)
			try:
				mode = os.lstat(path).st_mode
				# Never chmod through a symlink: it could point outside the tree.
				if stat.S_ISLNK(mode):
					continue
				if mode & (stat.S_IWGRP | stat.S_IWOTH):
					os.chmod(path, mode & ~(stat.S_IWGRP | stat.S_IWOTH))
			except OSError:
				continue
	try:
		mode = os.lstat(root).st_mode
		if not stat.S_ISLNK(mode):
			os.chmod(root, mode & ~(stat.S_IWGRP | stat.S_IWOTH))
	except OSError:
		pass


def _is_populated(private_root, bundled_root) -> bool:
	"""True if `private_root` already looks like a complete, safe copy."""
	import os

	if not os.path.isdir(private_root):
		return False

	for dirpath, _dirnames, filenames in os.walk(bundled_root):
		rel = os.path.relpath(dirpath, bundled_root)
		for filename in filenames:
			dest = os.path.join(private_root, rel, filename)
			if not os.path.isfile(dest):
				return False
			try:
				if os.stat(dest).st_nlink > 1:
					return False
			except OSError:
				return False
	return True
