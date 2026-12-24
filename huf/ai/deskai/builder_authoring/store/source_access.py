"""Whether the current user may put the records of a stored draft on a page.

A data script reads with ``frappe.db.get_all``, which ignores permissions. The source was checked when it was
written, but somebody else may publish or preview the draft, and roles change. So the scripts themselves are read
here: every DocType they name must be readable, with every record of it, by the user who is asking now.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.data import fields as rules
from huf.ai.deskai.builder_authoring.errors import BuilderError
from huf.ai.deskai.builder_authoring.store import drafts

CODE = "source_not_permitted"
TABLE = re.compile(r"`tab([^`]+)`")


def require_readable_sources(doc: Any) -> None:
	"""Refuse a draft with a source the current user cannot read in full."""
	hidden, partial = [], []
	for doctype in _doctypes(doc):
		readable = _owners(doctype)
		if not all(frappe.has_permission(name, "read") for name in readable):
			hidden.append(doctype)
		elif not all(rules.sees_every_record(name) for name in readable):
			partial.append(doctype)
	if hidden:
		raise BuilderError(
			CODE,
			f"This page shows records of {', '.join(hidden)}, which you cannot read.",
			"Ask somebody who can read them to review and publish it.",
		)
	if partial:
		raise BuilderError(
			CODE,
			f"This page shows records of {', '.join(partial)}, and some of those are hidden from you.",
			"Ask somebody who can read all of them to review and publish it.",
		)


def _doctypes(doc: Any) -> list[str]:
	"""DocTypes read by the page's data script and by those of the components it uses."""
	tree = drafts.tree_of(doc)
	scripts = [drafts.script_of(doc, None, tree), *(script for _, _, script in drafts.components(tree))]
	named = sorted({name for script in scripts for name in _named(script)})
	return sorted(frappe.get_all("DocType", filters={"name": ["in", named]}, pluck="name")) if named else []


def _named(script: str) -> Iterator[str]:
	"""Text a script passes to a ``frappe`` call as its DocType, or names as a table in SQL."""
	try:
		nodes = list(ast.walk(ast.parse(script or "")))
	except (SyntaxError, ValueError, RecursionError):
		return  # such a script does not run either
	for node in nodes:
		if isinstance(node, ast.Constant) and isinstance(node.value, str):
			yield from TABLE.findall(node.value)
		if not isinstance(node, ast.Call) or not _on_frappe(node.func):
			continue
		for value in [*node.args[:1], *(word.value for word in node.keywords if word.arg in ("doctype", "dt"))]:
			if isinstance(value, ast.Constant) and isinstance(value.value, str):
				yield value.value


def _on_frappe(func: Any) -> bool:
	"""``frappe.<...>`` at any depth, also behind other calls such as ``frappe.qb.from_("Event").select()``."""
	while isinstance(func, ast.Attribute | ast.Call):
		func = func.value if isinstance(func, ast.Attribute) else func.func
	return isinstance(func, ast.Name) and func.id == "frappe"


def _owners(doctype: str) -> list[str]:
	"""The DocTypes whose permissions cover it: itself, or for a child table every DocType that has it."""
	if not frappe.get_meta(doctype).get("istable"):
		return [doctype]
	found = set()
	for table, column in (("DocField", "parent"), ("Custom Field", "dt")):
		filters = {"options": doctype, "fieldtype": ["in", ["Table", "Table MultiSelect"]]}
		found.update(frappe.get_all(table, filters=filters, pluck=column))
	return sorted(found) or [doctype]
