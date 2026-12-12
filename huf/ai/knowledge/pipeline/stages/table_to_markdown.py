"""``table_to_markdown``: render tabular extractor output as Markdown tables.

Handles the two shapes the built-in extractors emit: xlsx (tab-separated rows
under ``## Sheet:`` headings) and csv (blank-line separated ``column: value``
records). Other file types are left untouched. Idempotent (a second pass finds
no tabs and no record blocks).
"""

from __future__ import annotations

import re

from ..base import Stage

_RECORD = re.compile(r"^([^:\n]{1,80}): (.*)$")


def _cell(v: str) -> str:
	return v.strip().replace("|", "\\|").replace("\n", " ")


def _table(rows: list[list[str]]) -> str:
	width = max(len(r) for r in rows)
	rows = [r + [""] * (width - len(r)) for r in rows]
	out = ["| " + " | ".join(_cell(c) for c in rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
	out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows[1:]]
	return "\n".join(out)


def tsv_block_to_markdown(text: str) -> str:
	"""Convert runs of 2+ tab-separated lines; other lines pass through."""
	lines, out, run = text.split("\n"), [], []

	def flush():
		if len(run) >= 2:
			out.append(_table([ln.split("\t") for ln in run]))
		else:
			out.extend(run)
		run.clear()

	for ln in lines:
		if "\t" in ln:
			run.append(ln)
		else:
			flush()
			out.append(ln)
	flush()
	return "\n".join(out)


def records_to_markdown(text: str) -> str:
	"""Convert csv ``name: value`` record blocks into one table (header = key union, first-seen order)."""
	blocks = [b for b in re.split(r"\n{2,}", text.strip()) if b.strip()]
	records = []
	for b in blocks:
		rec = {}
		for ln in b.split("\n"):
			m = _RECORD.match(ln)
			if not m or m.group(1) in rec:
				return text
			rec[m.group(1)] = m.group(2)
		records.append(rec)
	if len(records) < 2:
		return text
	keys: list[str] = []
	for rec in records:
		keys += [k for k in rec if k not in keys]
	return _table([keys] + [[rec.get(k, "") for k in keys] for rec in records])


class TableToMarkdownStage(Stage):
	name = "table_to_markdown"
	phase = "preprocess"
	version = "1"
	config_schema = {}

	def apply(self, doc, ctx, config):
		if not doc.text:
			return
		file_type = (doc.metadata or {}).get("file_type")
		if file_type == "xlsx":
			new = tsv_block_to_markdown(doc.text)
		elif file_type == "csv":
			new = records_to_markdown(doc.text)
		else:
			return
		doc.text = new
		doc.character_count = len(new)
