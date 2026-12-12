# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Remove the private File documents an import left behind for a deleted source.

``frappe.db.delete`` on Knowledge Input skips File cleanup, so uploaded files (and
their copies on disk) outlived the documents they belonged to. Collect them BEFORE
the inputs are deleted, remove them after. Best effort: never blocks the delete.
"""

from __future__ import annotations

import frappe

INPUT_DOCTYPE = "Knowledge Input"


def collect_input_files(source_name: str) -> list[str]:
	"""Names of private File docs that belong only to this source's inputs."""
	inputs = frappe.get_all(INPUT_DOCTYPE, filters={"knowledge_source": source_name}, fields=["name", "file"])
	urls = {row.file for row in inputs if row.file}
	if not urls:
		return []
	input_names = {row.name for row in inputs}
	files = frappe.get_all(
		"File",
		filters={"file_url": ("in", list(urls)), "is_private": 1},
		fields=["name", "file_url", "attached_to_doctype", "attached_to_name"],
	)
	mine = [f for f in files if _belongs_to_source(f, source_name, input_names)]
	return [f.name for f in mine if _unshared(f, {m.name for m in mine}, source_name)]


def _belongs_to_source(file_row, source_name: str, input_names: set) -> bool:
	kind, target = file_row.attached_to_doctype, file_row.attached_to_name
	if kind == INPUT_DOCTYPE:
		return target in input_names
	return kind == "Knowledge Source" and target == source_name


def _unshared(file_row, mine: set, source_name: str) -> bool:
	"""False when another document (other source's input, or another File row) uses the same file."""
	if frappe.db.exists(INPUT_DOCTYPE, {"file": file_row.file_url, "knowledge_source": ("!=", source_name)}):
		return False
	others = frappe.get_all("File", filters={"file_url": file_row.file_url, "name": ("not in", list(mine))}, pluck="name")
	return not others


def delete_files(names: list[str]) -> None:
	"""Delete File docs (and their disk copies); log and continue on any failure."""
	for name in names:
		try:
			frappe.delete_doc("File", name, ignore_permissions=True, force=True)
		except Exception as exc:  # noqa: BLE001 -- must never block the source delete
			_log(name, exc)


def _log(name: str, exc: Exception) -> None:
	try:
		frappe.log_error(
			title=f"Knowledge Source file cleanup failed: {name}"[:140], message=f"{type(exc).__name__}: {exc!s}"
		)
	except Exception:  # noqa: S110, BLE001
		pass
