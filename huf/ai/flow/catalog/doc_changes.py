"""What an ``on_update`` save changed, for doc-event triggers (``huf.ai.flow.triggers``).

On ``on_update`` the run's ``_trigger`` carries ``is_new`` (the save created the document), ``changed`` (the fields the
save changed, sorted; empty when new) and ``previous`` (the document before the save, filtered like the document; empty
when new). So a check can tell "status became Paid" from "status is Paid":
``input['_trigger']['previous']['status'] != 'Paid'`` (missing data counts as "is not", so a document created as Paid
passes too). A trigger's ``changed_fields`` skips the runs of saves that change none of them (``watched_change``).

``changed_fields`` and ``watched_change`` are pure; ``doc_changes`` reads the document's state before the save.
"""

from __future__ import annotations

import json
from typing import Callable

import frappe

# Bookkeeping that changes on every save: never reported as a change.
_CHANGE_IGNORED_KEYS = frozenset({"modified", "modified_by"})


def _comparable(value):
	"""A value as compared for "changed": child rows without their own bookkeeping keys."""
	if isinstance(value, list):
		return [
			{k: v for k, v in row.items() if k not in _CHANGE_IGNORED_KEYS} if isinstance(row, dict) else row
			for row in value
		]
	return value


def changed_fields(now: dict, before: dict) -> list[str]:
	"""Pure. The keys whose value differs between two payload rows (bookkeeping and ``_`` keys ignored), sorted."""
	keys = (set(now) | set(before)) - _CHANGE_IGNORED_KEYS
	return sorted(
		k for k in keys if not str(k).startswith("_") and _comparable(now.get(k)) != _comparable(before.get(k))
	)


def index_entry(flow_id: str, owner: str, node: dict, frappe_event: str) -> dict:
	"""Pure. One doc-event index entry; an ``on_update`` node's ``changed_fields`` rides along."""
	entry = {"flow": flow_id, "owner": owner, "node": node.get("id")}
	watched = (node.get("config") or {}).get("changed_fields")
	if frappe_event == "on_update" and isinstance(watched, list) and watched:
		entry["changed_fields"] = [str(f) for f in watched]
	return entry


def change_info(changes: tuple[list[str] | None, dict]) -> dict:
	"""Pure. The ``_trigger`` keys for a ``doc_changes`` result."""
	changed, previous = changes
	return {"is_new": changed is None, "changed": changed or [], "previous": previous}


def watched_change(entry: dict, changed: list[str] | None) -> bool:
	"""Pure. Does a doc-event entry fire for this change? ``changed`` None means the save created the document."""
	watched = entry.get("changed_fields")
	if not watched or changed is None:
		return True
	return bool(set(watched) & set(changed))


def doc_changes(doc, owner: str, filter_row: Callable) -> tuple[list[str] | None, dict]:
	"""``(changed fields, the document before the save)`` for an ``on_update``, both as ``owner`` may read them.

	``(None, {})`` when this save created the document (no state before it). A field the owner cannot read
	is never reported, neither its value nor that it changed (``filter_row`` is the trigger payload filter).
	"""
	before = doc.get_doc_before_save()
	if before is None:
		return None, {}
	now = filter_row(json.loads(frappe.as_json(doc.as_dict())), doc.doctype, owner)
	old = filter_row(json.loads(frappe.as_json(before.as_dict())), doc.doctype, owner)
	return changed_fields(now, old), old
