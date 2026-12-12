"""Destructive cleanup for a deleted Knowledge Source.

Frappe runs ``on_trash`` BEFORE it checks links, so nothing destructive may happen
there: a blocked delete would leave a source whose index is already gone. The
controller snapshots the backend config in ``on_trash`` (no side effects) and calls
``run_teardown`` from ``after_delete``, which only runs once the delete is certain.
"""

import os

import frappe
from frappe.utils import get_files_path

from huf.ai.knowledge.sources.storage_cleanup import remove_path, remove_sqlite_files


def snapshot_teardown(source) -> dict:
	"""Capture what cleanup needs while the document and its secrets still exist."""
	config = None
	try:
		from huf.ai.knowledge.indexer import _build_backend_config

		config = _build_backend_config(source)
	except Exception as exc:
		frappe.logger("huf").warning(f"Teardown config for {source.name} unavailable: {exc!s}")
	return {"name": source.name, "knowledge_type": source.knowledge_type, "config": config}


def _local_paths(name: str) -> list[str]:
	base = os.path.join(get_files_path(is_private=True), "knowledge")
	safe = frappe.scrub(name)
	return [
		os.path.join(base, f"{safe}_faiss"),
		os.path.join(base, f"{safe}_chroma"),
		os.path.join(base, f"{safe}.zvec"),
	]


def _log_failure(name: str, stage: str, exc: Exception) -> None:
	"""Record a best-effort cleanup failure in Error Log; never raise (must not block the delete)."""
	try:
		frappe.log_error(
			title=f"Knowledge Source teardown ({stage}) failed: {name}"[:140],
			message=f"{type(exc).__name__}: {exc!s}",
		)
	except Exception:
		pass


def run_teardown(snapshot: dict) -> list[str]:
	"""Remove the index everywhere; log and continue on failure. Returns failure notes."""
	name = snapshot["name"]
	failures: list[str] = []
	log = frappe.logger("huf")

	from huf.ai.knowledge.ingestion.storage_names import is_local_storage, owns_local_files

	owns_files = owns_local_files(snapshot)  # False: another source claims the same file names

	# 1. Ask the backend (covers external stores: collection / namespace / table rows).
	if snapshot.get("config") is not None and snapshot.get("knowledge_type") and (
		owns_files or not is_local_storage(snapshot)
	):
		try:
			from huf.ai.knowledge.backends import get_backend

			backend = get_backend(snapshot["knowledge_type"])()
			backend.create_index_if_missing = False  # destroying must never create a store
			backend.initialize(name, snapshot["config"])
			backend.destroy()
		except Exception as exc:
			failures.append(f"backend: {exc!s}")
			_log_failure(name, "backend", exc)

	# 2. Safety net for local files, independent of whether the backend could open.
	try:
		if not owns_files:
			return failures
		base = os.path.join(get_files_path(is_private=True), "knowledge")
		remove_sqlite_files(os.path.join(base, f"{frappe.scrub(name)}.sqlite3"))
		for path in _local_paths(name):
			remove_path(path)
	except Exception as exc:
		failures.append(f"files: {exc!s}")
		_log_failure(name, "files", exc)
	return failures


def delete_dependents(name: str) -> None:
	"""Remove records that only exist for this source (inputs first: they link ingestions)."""
	from huf.ai.knowledge.ingestion.file_cleanup import collect_input_files, delete_files

	try:
		files = collect_input_files(name)  # must run while the inputs still exist
	except Exception as exc:  # noqa: BLE001 -- never block the delete
		files = []
		_log_failure(name, "files-collect", exc)
	from huf.ai.knowledge.parent_store import delete_parents_for_source

	try:
		delete_parents_for_source(name)
	except Exception as exc:  # noqa: BLE001 -- never block the delete
		_log_failure(name, "parent-chunks", exc)
	for doctype in ("Knowledge Input", "Knowledge Ingestion", "Knowledge Retrieval Log"):
		frappe.db.delete(doctype, {"knowledge_source": name})
	delete_files(files)


def delete_index_file(source) -> None:
	"""Delete the exported SQLite artifact attached to the source, if any."""
	if not source.sqlite_file:
		return
	try:
		file_doc = frappe.get_doc("File", {"file_url": source.sqlite_file})
		# System cleanup after the delete is certain; permission was verified by the controller lifecycle.
		file_doc.delete(ignore_permissions=True)
	except Exception:
		pass


def rename_local_storage(old: str, new: str) -> None:
	"""Move local index files when a source is renamed so they are not orphaned."""
	base = os.path.join(get_files_path(is_private=True), "knowledge")
	o, n = frappe.scrub(old), frappe.scrub(new)
	if o == n:
		return
	pairs = [(f"{o}_faiss", f"{n}_faiss"), (f"{o}_chroma", f"{n}_chroma"), (f"{o}.zvec", f"{n}.zvec")]
	pairs += [(f"{o}.sqlite3{x}", f"{n}.sqlite3{x}") for x in ("", "-wal", "-shm", "-journal")]
	for src, dst in pairs:
		src_p, dst_p = os.path.join(base, src), os.path.join(base, dst)
		if os.path.lexists(src_p) and not os.path.lexists(dst_p):
			try:
				os.rename(src_p, dst_p)
			except OSError as exc:
				_log_failure(old, "rename", exc)
