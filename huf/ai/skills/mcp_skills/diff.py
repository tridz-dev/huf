# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Digests, the local-edit baseline and the refresh diff for skills imported from MCP servers.

The baseline (``Skill.local_baseline``) is a digest of every field a refresh overwrites: title,
description, version, author, instructions and the supporting files. It is taken from the values
*as stored* (after Frappe has validated and saved them), so a field that the framework rewrote
cannot make the skill look locally edited straight after import. A skill imported before the
field existed has no baseline: that is "unknown", never "unedited".
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import unicodedata
from typing import Any

import frappe
from frappe.utils import sanitize_html

DIFF_TEXT_LIMIT = 4000
_WHITESPACE = re.compile(r"\s+")

BASELINE_MATCH = "match"
BASELINE_EDITED = "edited"
BASELINE_UNKNOWN = "unknown"

# Fields a refresh overwrites besides the files; they are what the baseline covers.
BASELINE_FIELDS = ("title", "description", "version", "author", "instructions")


def sha256_text(data: str | bytes) -> str:
	raw = data.encode("utf-8") if isinstance(data, str) else data
	return "sha256:" + hashlib.sha256(raw).hexdigest()


def legacy_normalize_text(text: str | None) -> str:
	"""The comparison form written by earlier versions: BOM, line endings, trailing blanks and the
	blank space around the text are ignored. Kept so a digest recorded then still matches."""
	lines = (text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
	return "\n".join(line.rstrip() for line in lines).strip()


def normalize_text(text: str | None) -> str:
	"""``text`` reduced to what a reader sees, for deciding whether two instruction texts differ.

	Format characters (zero-width space and joiners, BOM, bidi marks, soft hyphen) are dropped, the
	text is NFKC-normalised and case-folded, and every run of whitespace, line breaks and indentation
	included, becomes one space. Two texts that differ only in those ways compare equal."""
	text = "".join(ch for ch in (text or "") if unicodedata.category(ch) != "Cf")
	text = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())
	return _WHITESPACE.sub(" ", text).strip()


def sha256_normalized(text: str | None) -> str:
	return sha256_text(normalize_text(text))


def digest_variants(text: str | None) -> tuple[str, str, str]:
	"""Digests of ``text`` under the current normalisation, the earlier one and unnormalised, newest
	first. A digest recorded by any version of the code matches one of them."""
	return (
		sha256_normalized(text),
		sha256_text(legacy_normalize_text(text)),
		sha256_text(text or ""),
	)


def truncate(value: Any, limit: int = 140) -> str:
	return str(value or "")[:limit]


def canonical_json(value: Any) -> str:
	return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))


def compute_baseline(fields: dict[str, Any], files: list[tuple[str, str]]) -> str:
	"""Digest of the imported content: ``fields`` (see ``BASELINE_FIELDS``) and ``(path, content)``."""
	return sha256_text(
		canonical_json(
			{
				"fields": {key: fields.get(key) or "" for key in BASELINE_FIELDS},
				"files": sorted((path, sha256_text(content or "")) for path, content in files),
			}
		)
	)


def doc_baseline(doc) -> str:
	"""The baseline of a Skill document as it is now."""
	return compute_baseline(
		{key: doc.get(key) for key in BASELINE_FIELDS},
		[(row.file_path, row.content or "") for row in doc.get("skill_files") or []],
	)


def baseline_state(doc) -> str:
	"""``match`` (untouched), ``edited``, or ``unknown`` (no baseline was recorded at import)."""
	stored = (doc.get("local_baseline") or "").strip()
	if not stored:
		return BASELINE_UNKNOWN
	return BASELINE_MATCH if stored == doc_baseline(doc) else BASELINE_EDITED


def local_edits(doc) -> bool:
	"""True unless the stored content is known to match what was imported."""
	return baseline_state(doc) != BASELINE_MATCH


def reconcile_stored(doc, fetched: dict[str, str]) -> list[str]:
	"""After an insert or save: reload and make digests and baseline describe what is stored.

	``fetched`` maps field name to the text that was meant to be stored. Returns the fields whose
	stored value differs from it (Frappe sanitises ``<``/``>`` in Data and Small Text fields).
	Nothing here changes content; it only repairs the derived values.
	"""
	doc.reload()
	for row in doc.get("skill_files") or []:
		digest = sha256_text(row.content or "")
		size = len((row.content or "").encode("utf-8"))
		if row.digest != digest or row.size != size:
			frappe.db.set_value(
				"Skill File", row.name, {"digest": digest, "size": size}, update_modified=False
			)
	current = doc_baseline(doc)
	if (doc.local_baseline or "") != current:
		doc.db_set("local_baseline", current, update_modified=False)
	return sorted(key for key, value in fetched.items() if (doc.get(key) or "") != value)


def stored_form(value: str) -> str:
	"""What Frappe would store for ``value`` in a sanitised field."""
	return sanitize_html(value) if ("<" in value or ">" in value) else value


def _unified(old: str, new: str, label: str) -> str:
	lines = difflib.unified_diff(
		(old or "").splitlines(),
		(new or "").splitlines(),
		f"{label} (stored)",
		f"{label} (server)",
		lineterm="",
	)
	return truncate("\n".join(lines), DIFF_TEXT_LIMIT)


def diff(doc, snapshot) -> dict[str, Any]:
	"""What a refresh would change: files added, removed and changed, plus text diffs."""
	stored = {row.file_path: row for row in doc.get("skill_files") or []}
	fresh = {f["file_path"]: f for f in snapshot.files}
	added = sorted(set(fresh) - set(stored))
	removed = sorted(set(stored) - set(fresh))
	changed = sorted(
		p for p in set(stored) & set(fresh) if sha256_text(stored[p].content or "") != fresh[p]["digest"]
	)
	return {
		"added": added,
		"removed": removed,
		"changed": changed,
		"instructions_changed": (doc.instructions or "") != snapshot.instructions,
		"description_changed": (doc.description or "") != stored_form(snapshot.description),
		"diffs": {
			"SKILL.md": _unified(doc.instructions, snapshot.instructions, "SKILL.md"),
			**{p: _unified(stored[p].content, fresh[p]["content"], p) for p in changed},
		},
	}
