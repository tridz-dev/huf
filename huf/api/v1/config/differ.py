"""Content hashing and field-level diffing for declarative config.

Pure helpers; the live document is anything exposing `.get(fieldname)`.
"""

from __future__ import annotations

import hashlib
import json


def content_hash(kind: str, name: str, spec: dict) -> str:
	payload = json.dumps(
		{"kind": kind, "name": name, "spec": spec}, sort_keys=True, separators=(",", ":"), default=str
	)
	return hashlib.sha256(payload.encode()).hexdigest()


def norm(value):
	"""Canonical form so `0`/`False`/`None`/`""` and `1`/`1.0` compare sensibly."""
	if value is None:
		return ""
	if isinstance(value, bool):
		return int(value)
	if isinstance(value, (int, float)):
		return float(value)
	return str(value)


def diff_scalars(live, desired: dict) -> list[dict]:
	changes = []
	for fieldname, want in desired.items():
		have = live.get(fieldname)
		if norm(have) != norm(want):
			changes.append({"field": fieldname, "from": have, "to": want})
	return changes


def project_rows(rows, keys) -> list[dict]:
	return [{k: norm(_get(row, k)) for k in keys} for row in rows or []]


def _get(row, key):
	return row.get(key) if hasattr(row, "get") else getattr(row, key, None)


def diff_table(live_rows, desired_rows: list[dict], key: str, row_keys) -> dict | None:
	"""Return a change entry when the desired child rows differ from the live ones."""
	keys = list(row_keys)
	if project_rows(live_rows, keys) == project_rows(desired_rows, keys):
		return None
	return {
		"from": [_get(r, key) for r in live_rows or []],
		"to": [_get(r, key) for r in desired_rows],
	}
