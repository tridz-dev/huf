"""``doc_type``: rule-based document type tag in ``metadata.doc_type``."""

from __future__ import annotations

import os

from ..base import Stage

EXT_TYPES = {
	".pdf": "pdf", ".docx": "document", ".doc": "document", ".txt": "text", ".md": "text",
	".csv": "spreadsheet", ".xlsx": "spreadsheet", ".xls": "spreadsheet",
	".pptx": "presentation", ".html": "web_page", ".htm": "web_page",
}
TITLE_RULES = [
	("invoice", ("invoice", "receipt", "bill")),
	("contract", ("contract", "agreement", "nda", "terms")),
	("resume", ("resume", "curriculum vitae", "cv")),
	("faq", ("faq", "frequently asked")),
	("manual", ("manual", "guide", "handbook", "readme")),
	("report", ("report", "summary", "analysis")),
]


def classify(title: str | None, file_type: str | None, default: str = "other") -> str:
	"""Title keywords win over extension; first matching rule wins."""
	t = (title or "").lower()
	words = set(t.replace("_", " ").replace("-", " ").replace(".", " ").split())
	for kind, keys in TITLE_RULES:
		if any((k in words) if " " not in k else (k in t) for k in keys):
			return kind
	ext = os.path.splitext(t)[1] or (f".{file_type}" if file_type else "")
	return EXT_TYPES.get(ext.lower(), default)


class DocTypeStage(Stage):
	name = "doc_type"
	phase = "preprocess"
	version = "1"
	config_schema = {
		"default": {"type": "string", "default": "other"},
		"overwrite": {"type": "boolean", "default": False},
	}

	def apply(self, doc, ctx, config):
		if doc.metadata.get("doc_type") and not config["overwrite"]:
			return
		kind = classify(doc.title, (doc.metadata or {}).get("file_type"), config["default"])
		doc.metadata = {**(doc.metadata or {}), "doc_type": kind}
