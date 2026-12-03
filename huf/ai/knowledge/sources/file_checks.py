# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Per-file checks for bulk imports: one bad file must never fail the whole import.

``unusable_reason`` spots files that cannot become a document before a File record
is created (empty, or an extension that does not match the content). The skip
reasons are the Knowledge Input ``skip_reason`` options shown in plain words by
the UI.
"""

from __future__ import annotations

# Container formats: a real file starts with these bytes.
_ZIP_MAGIC = b"PK"
_OFFICE_EXTENSIONS = (".docx", ".xlsx", ".pptx")
PDF_MAGIC = b"%PDF-"
PDF_HEADER_WINDOW = 1024  # readers accept a few stray bytes before the header


def unusable_reason(filename: str, content: bytes | None) -> str | None:
	"""Skip reason for content that cannot be indexed, else None."""
	if not content:
		return "No Text"
	name = (filename or "").lower()
	if name.endswith(".pdf") and PDF_MAGIC not in content[:PDF_HEADER_WINDOW]:
		return "Damaged"
	if name.endswith(_OFFICE_EXTENSIONS) and not content.startswith(_ZIP_MAGIC):
		return "Damaged"
	return None
