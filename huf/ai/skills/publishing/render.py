# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Render a Skill record to SKILL.md and parse SKILL.md back into Skill fields.

Only the fields named in ``RENDERED_FIELDS`` are read from the record. Nothing about where the
skill came from (``source_*``, ``provider_app``, digests, flags) can reach the frontmatter.
"""

from __future__ import annotations

import json
from typing import Any

import yaml

from huf.ai.skills.publishing.frontmatter import published_name, split_skill_md

# Frontmatter key order is fixed so the same record always renders the same bytes.
FRONTMATTER_KEYS = ("name", "description", "license", "compatibility", "allowed-tools", "metadata")
# Skill fields carried inside ``metadata`` (the spec has no top-level keys for them).
DERIVED_METADATA = (
	("title", "title"),
	("category", "skill_category"),
	("version", "version"),
	("author", "author"),
)
DERIVED_METADATA_KEYS = tuple(key for key, _field in DERIVED_METADATA)
RENDERED_FIELDS = (
	"skill_name",
	"title",
	"skill_category",
	"description",
	"version",
	"author",
	"license",
	"compatibility",
	"allowed_tools",
	"skill_metadata",
	"instructions",
)


# YAML 1.1 treats these as line breaks, so a plain or single-quoted scalar holding one is folded
# into a space when the file is read back. Double quotes escape them.
_YAML_LINE_BREAKS = "\x85\u2028\u2029"


class _FrontmatterDumper(yaml.SafeDumper):
	pass


def _represent_str(dumper: yaml.SafeDumper, data: str):
	style = '"' if any(char in data for char in _YAML_LINE_BREAKS) else None
	return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_FrontmatterDumper.add_representer(str, _represent_str)


def load_skill_metadata(raw: Any) -> tuple[dict[str, str], str | None]:
	"""Parse the ``skill_metadata`` field. Returns (mapping, error); the mapping is {} on error."""
	if raw in (None, ""):
		return {}, None
	if isinstance(raw, dict):
		value = raw
	else:
		try:
			value = json.loads(raw)
		except (TypeError, ValueError):
			return {}, "metadata is not valid JSON"
	if not isinstance(value, dict):
		return {}, "metadata must be a JSON object"
	if not all(isinstance(key, str) and isinstance(item, str) for key, item in value.items()):
		return {}, "metadata must map strings to strings"
	return value, None


def _text(value: Any) -> str:
	return "" if value is None else str(value)


def frontmatter_of(doc) -> dict[str, Any]:
	"""The SKILL.md frontmatter mapping for ``doc`` (a Skill document or a dict of its fields)."""
	get = doc.get
	frontmatter: dict[str, Any] = {
		"name": published_name(get("skill_name")),
		"description": _text(get("description")),
	}
	for key, field in (
		("license", "license"),
		("compatibility", "compatibility"),
		("allowed-tools", "allowed_tools"),
	):
		value = _text(get(field))
		if value.strip():
			frontmatter[key] = value

	metadata = {key: _text(get(field)) for key, field in DERIVED_METADATA if _text(get(field)).strip()}
	extra, _error = load_skill_metadata(get("skill_metadata"))
	for key, value in extra.items():
		metadata.setdefault(key, value)  # a reserved key is refused at publish time; never overrides
	if metadata:
		frontmatter["metadata"] = metadata
	return frontmatter


def render_skill_md(doc) -> tuple[str, dict[str, Any]]:
	"""Return (SKILL.md text, frontmatter dict) for ``doc``.

	The frontmatter dict is what YAML yields for the emitted block, which is the identity SEP-2640
	requires between a ``skills/list`` entry and the file it describes. It is read back from the
	block rather than returned as built, so a value YAML would rewrite (for example one holding
	U+0085) can never make the two differ.
	"""
	frontmatter = frontmatter_of(doc)
	block = yaml.dump(
		frontmatter,
		Dumper=_FrontmatterDumper,
		sort_keys=False,
		allow_unicode=True,
		width=10**9,
		default_flow_style=False,
	)
	return f"---\n{block}---\n{_text(doc.get('instructions'))}", yaml.safe_load(block)


def parse_skill_md(text: str) -> dict[str, Any]:
	"""Inverse of ``render_skill_md``: the Skill field values a SKILL.md describes.

	``skill_name`` is the spec name (hyphens). Raises ``ValueError`` when the file is malformed.
	"""
	metadata, body = split_skill_md(text)
	fields: dict[str, Any] = {
		"skill_name": _text(metadata.get("name")),
		"description": _text(metadata.get("description")),
		"license": _text(metadata.get("license")),
		"compatibility": _text(metadata.get("compatibility")),
		"allowed_tools": _text(metadata.get("allowed-tools")),
		"instructions": body,
	}
	extra = metadata.get("metadata")
	extra = dict(extra) if isinstance(extra, dict) else {}
	for key, field in DERIVED_METADATA:
		value = extra.pop(key, "")
		fields[field] = value if isinstance(value, str) else ""
	fields["skill_metadata"] = {str(key): value for key, value in extra.items()}
	return fields
