# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Entry points of a ``Solution`` manifest: normalise, read the live bindings, diff.

An entry point is a Gateway Binding that belongs to the solution. Its identity in a manifest is the match: the match type
plus the sorted match values, so reordering keywords is not a change. Pure helpers except ``live_entries``.
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import differ
from huf.api.v1.errors import ValidationError

PRIORITY = {"Keyword": 1, "Ad or link tag": 2, "Catch-all": 8, "Triage": 9}
MATCH_TYPES = tuple(PRIORITY)
_MULTI = ("Keyword", "Ad or link tag")
_KEYS = {"match_type", "match_values", "priority", "cap_per_day", "allow_first_message", "is_enabled", "scope_override"}
COMPARED = ("gateway", "match_values", "priority", "cap_per_day", "allow_first_message", "is_enabled", "scope_override")


def validate(label: str, rows) -> None:
	if not isinstance(rows, list):
		raise ValidationError(f"{label}: spec.entry_points must be a list.")
	seen = set()
	for i, row in enumerate(rows):
		where = f"{label}: spec.entry_points[{i}]"
		if not isinstance(row, dict):
			raise ValidationError(f"{where} must be an object.")
		unknown = set(row) - _KEYS
		if unknown:
			raise ValidationError(f"{where}: unknown field {sorted(unknown)[0]}.")
		if row.get("match_type") not in MATCH_TYPES:
			raise ValidationError(f"{where}.match_type must be one of: {', '.join(MATCH_TYPES)}.")
		values = row.get("match_values", [])
		if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
			raise ValidationError(f"{where}.match_values must be a list of strings.")
		if row["match_type"] in _MULTI and not [v for v in values if v.strip()]:
			raise ValidationError(f"{where}: {row['match_type']} needs at least one value.")
		for key in ("priority", "cap_per_day"):
			if key in row and (isinstance(row[key], bool) or not isinstance(row[key], int)):
				raise ValidationError(f"{where}.{key} must be an integer.")
		for key in ("allow_first_message", "is_enabled"):
			if key in row and not isinstance(row[key], bool):
				raise ValidationError(f"{where}.{key} must be a boolean.")
		if row.get("scope_override", "") not in ("", "Only approved contacts", "Allow list"):
			raise ValidationError(f"{where}.scope_override must be empty, 'Only approved contacts' or 'Allow list'.")
		ident = identity(row)
		if ident in seen:
			raise ValidationError(f"{label}: spec.entry_points lists the same match twice ({ident}).")
		seen.add(ident)


def _values(row) -> list[str]:
	return [str(v).strip() for v in (row.get("match_values") or []) if str(v).strip()]


def identity(row: dict) -> str:
	return f"{row['match_type']}:{','.join(sorted(v.lower() for v in _values(row)))}"


def desired(spec: dict, purpose: str | None) -> dict[str, dict]:
	"""Manifest entry points keyed by identity, with the defaults the write path would apply."""
	out = {}
	for row in spec.get("entry_points") or []:
		scope = row.get("scope_override") or ""
		if purpose == "team":
			scope = "Allow list"
		out[identity(row)] = {
			"match_type": row["match_type"], "gateway": spec.get("gateway"), "match_values": _values(row),
			"priority": row.get("priority", PRIORITY[row["match_type"]]), "cap_per_day": row.get("cap_per_day", 0),
			"allow_first_message": row.get("allow_first_message", False), "is_enabled": row.get("is_enabled", True),
			"scope_override": scope,
		}
	return out


def live_entries(solution: str) -> dict[str, dict]:
	"""The solution's Gateway Bindings keyed by identity (a Triage binding is match type Triage)."""
	out = {}
	for b in frappe.get_all(
		"Gateway Binding", filters={"solution": solution}, order_by="creation asc",
		fields=["name", "gateway", "match_type", "match_value", "target_type", "priority", "cap_per_day", "allow_first_message", "is_enabled", "scope_override"],
	):
		match_type = "Triage" if b.target_type == "Triage" else b.match_type
		row = {
			"name": b.name, "match_type": match_type, "gateway": b.gateway,
			"match_values": [v.strip() for v in (b.match_value or "").split(",") if v.strip()],
			"priority": b.priority, "cap_per_day": b.cap_per_day or 0, "allow_first_message": bool(b.allow_first_message),
			"is_enabled": bool(b.is_enabled), "scope_override": b.scope_override or "",
		}
		out.setdefault(identity(row), row)
	return out


def _same(field: str, have, want) -> bool:
	if field == "match_values":
		return sorted(v.lower() for v in have or []) == sorted(v.lower() for v in want or [])
	return differ.norm(have) == differ.norm(want)


def diff(live: dict[str, dict], want: dict[str, dict]) -> list[dict]:
	"""Per-entry changes: `{entry, action, fields?}` for added, removed and changed entry points."""
	changes = []
	for key, row in want.items():
		if key not in live:
			changes.append({"entry": key, "action": "add"})
			continue
		fields = [f for f in COMPARED if _same(f, live[key].get(f), row.get(f)) is False]
		if fields:
			changes.append({"entry": key, "action": "update", "fields": fields})
	changes += [{"entry": key, "action": "remove"} for key in live if key not in want]
	return changes
