# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Re-uploading a file with the same name to an Upload import.

Semantics (per Knowledge Source):

* The identity of an uploaded file is its file name, not its File document, so
  a second upload of "notes.pdf" maps onto the same Knowledge Input row.
* Same name, same content (checksum) -> no-op (row stays Indexed, marked Unchanged).
* Same name, different content -> the row is reused and re-indexed, and the
  chunks of the old content are removed from the backend at once, so search can
  never return stale text (even if the new file fails to extract).
* Rows created before this rule keyed on the File docname (``upload://FILE-x``);
  they are adopted by file name the first time the name is uploaded again.
"""

from __future__ import annotations

import os

import frappe

NAME_KEY_PREFIX = "upload-name://"
LEGACY_KEY_PREFIX = "upload://"
MAX_KEY_LEN = 255


def upload_key(file_name: str | None, fallback: str) -> str:
	"""Name-based external key for an uploaded file (``fallback`` = File docname)."""
	name = (file_name or "").strip() or fallback
	return (NAME_KEY_PREFIX + name)[:MAX_KEY_LEN]


def original_file_name(file_name: str | None, content_hash: str | None) -> str | None:
	"""The name the user uploaded, undoing Frappe's collision rename.

	When a file of the same name is already on disk, Frappe stores the new File
	as ``<stem><last 6 of content_hash><ext>`` (``notes.txt`` -> ``notes1f37ea.txt``).
	That suffix is not part of the file's identity, so it is stripped when (and
	only when) it equals the File's own content-hash tail."""
	if not file_name or not content_hash:
		return file_name
	suffix = content_hash[-6:]
	stem, ext = os.path.splitext(file_name)
	if len(suffix) == 6 and len(stem) > 6 and stem.endswith(suffix):
		return stem[:-6] + ext
	return file_name


def is_name_key(external_key: str | None) -> bool:
	return bool(external_key) and external_key.startswith(NAME_KEY_PREFIX)


def upload_file_ref(entry: str | dict) -> str:
	return entry["file"] if isinstance(entry, dict) else entry


def adopt_legacy_row(
	source_name: str, external_key: str, file_ref: str | None, client_filename: str | None = None
) -> str | None:
	"""Find a pre-rule Upload row for this file name and move it to the name key.

	Returns the row name, or None. Picks the newest row when several legacy
	rows share the name."""
	if not is_name_key(external_key) or not file_ref:
		return None
	file_name = client_filename
	if file_name is None:
		stored_name, content_hash = frappe.db.get_value(
			"File", file_ref, ["file_name", "content_hash"]
		) or (None, None)
		file_name = original_file_name(stored_name, content_hash)
	if not file_name:
		return None
	# Older scanners truncated long keys. Only adopt one when the stored
	# filename identifies the same file, since several names can share a prefix.
	prior_key = upload_key(file_name, file_ref)
	if prior_key != external_key:
		prior = frappe.db.get_value(
			"Knowledge Input",
			{"knowledge_source": source_name, "external_key": prior_key},
			["name", "file_name"],
			as_dict=True,
		)
		if prior and prior.file_name == file_name:
			frappe.db.set_value("Knowledge Input", prior.name, "external_key", external_key, update_modified=False)
			return prior.name
	rows = frappe.get_all(
		"Knowledge Input",
		filters={
			"knowledge_source": source_name,
			"file_name": file_name,
			"external_key": ("like", LEGACY_KEY_PREFIX + "%"),
		},
		fields=["name", "external_key"],
		order_by="creation desc",
	)
	rows = [r for r in rows if not is_name_key(r.external_key)]
	if not rows:
		return None
	frappe.db.set_value("Knowledge Input", rows[0].name, "external_key", external_key, update_modified=False)
	return rows[0].name


def purge_stale_chunks(source_name: str, knowledge_input: str) -> int:
	"""Delete the indexed chunks (and stored parent chunks) of ``knowledge_input`` from the source's backend."""
	from huf.ai.knowledge.backends import get_backend
	from huf.ai.knowledge.indexer import _build_backend_config

	source = frappe.get_doc("Knowledge Source", source_name)
	backend = get_backend(source.knowledge_type)()
	backend.initialize(source.name, _build_backend_config(source))
	removed = backend.delete_chunks(knowledge_input)
	# Parent chunks (parent-document retrieval) live in a separate store: drop them too.
	from huf.ai.knowledge.parent_store import delete_parents_for_input

	delete_parents_for_input(knowledge_input)
	frappe.db.set_value(
		"Knowledge Input", knowledge_input, {"chunks_created": 0, "character_count": 0}, update_modified=False
	)
	return removed or 0
