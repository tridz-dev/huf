"""Scrub known Knowledge Source secret values out of free text such as Error Log rows."""

from __future__ import annotations

import json
import re
from typing import Any

from huf.ai.knowledge.api.secret_mask import PLACEHOLDER, split_config

MIN_SECRET_LENGTH = 6
_URL_PASSWORD = re.compile(r"(://[^:/@\s]*:)([^@/\s]+)(@)")


def leaf_strings(value: Any) -> set[str]:
	if isinstance(value, str):
		found = {value} if len(value) >= MIN_SECRET_LENGTH else set()
		return found | {m.group(2) for m in _URL_PASSWORD.finditer(value) if len(m.group(2)) >= MIN_SECRET_LENGTH}
	if isinstance(value, dict):
		return set().union(*(leaf_strings(v) for v in value.values())) if value else set()
	if isinstance(value, list):
		return set().union(*(leaf_strings(v) for v in value)) if value else set()
	return set()


def secret_values(stored: dict | None, column_text: Any) -> set[str]:
	"""Every secret value known for one source: the stored ones plus any still plaintext in the column."""
	found = leaf_strings(stored or {})
	try:
		data = json.loads(column_text) if isinstance(column_text, str) and column_text.strip() else None
	except ValueError:
		data = None
	if isinstance(data, dict):
		found |= leaf_strings(split_config(data)[1])
	return found


def scrub_text(text: str | None, values: set[str]) -> str | None:
	if not text:
		return text
	for value in sorted(values, key=len, reverse=True):
		text = text.replace(value, PLACEHOLDER)
	return text
