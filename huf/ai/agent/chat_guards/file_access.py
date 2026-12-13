"""File read checks for chat uploads and OCR."""

from __future__ import annotations

import frappe


def require_file_read(file_doc):
	"""Return ``file_doc`` only if the current user may read it (private files of other users are refused)."""
	from huf.permissions import can_read_file

	if not can_read_file(file_doc):
		raise frappe.PermissionError(f"Not permitted to read File {file_doc.name}")
	return file_doc
