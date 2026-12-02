# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Template sample parsing and personal-data checks, split out of ``whatsapp_templates``."""

from __future__ import annotations

import re
from typing import Any

from huf.ai.gateway_adapters import whatsapp_templates as wt

_EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_DIGIT_RUN_RE = re.compile(r"\d{7,}")
_SAMPLE_SEP_RE = re.compile(r"[\s\-().+]")


def _parse_named_samples(field: str, raw: Any, errors: list[dict[str, str]]) -> dict[str, str] | None:
	"""``{name: example}`` dict, or list of ``{name, example}`` -> ordered dict; None when absent."""
	if raw in (None, "", [], {}):
		return None
	out: dict[str, str] = {}
	if isinstance(raw, dict):
		items = [{"name": k, "example": v} for k, v in raw.items()]
	elif isinstance(raw, (list, tuple)):
		items = list(raw)
	else:
		errors.append(wt._e(field, "invalid", "Named samples must be a list of {name, example} or a name->example map."))
		return None
	for i, item in enumerate(items):
		if not isinstance(item, dict):
			errors.append(wt._e(f"{field}[{i}]", "invalid", "Each named sample must be {name, example}."))
			continue
		name = str(item.get("name") or item.get("param_name") or "").strip()
		example = item.get("example") if item.get("example") is not None else item.get("value")
		if not name:
			errors.append(wt._e(f"{field}[{i}].name", "required", "Named sample needs a name."))
			continue
		out[name] = str(example if example is not None else "").strip()
	return out


def _personal_data(field: str, value: str, errors: list[dict[str, str]]) -> None:
	# Meta asks for examples without real customer data. The exact detector is ours.  # unverified (from memory)
	if _EMAIL_RE.search(value) or _DIGIT_RUN_RE.search(_SAMPLE_SEP_RE.sub("", value)):
		errors.append(
			wt._e(field, "sample_looks_like_personal_data", "Samples must not look like a phone number or email address.")
		)
