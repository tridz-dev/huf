# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""SKILL.md frontmatter rules shared by the renderer, the publish check and the app-folder scan.

``validate_frontmatter`` and ``FRONTMATTER`` are a copy of the rules Frappe v16.64 applies in
``frappe/mcp/skill_files.py`` (the Agent Skills spec), so a bundle that passes here is one Frappe
would also serve.
"""

from __future__ import annotations

import json
import re

import yaml

# A SKILL.md frontmatter block is a few hundred bytes (description 1024 and compatibility 500
# characters at most), so anything past this is refused before YAML sees it.
MAX_FRONTMATTER_BYTES = 64 * 1024
# Belt and braces: whatever the parser returns must also serialise to this much or less (json.dumps
# and canonical_json run on it later). With aliases refused the tree cannot outgrow its source.
MAX_FRONTMATTER_SERIALISED = 64 * 1024
# Real frontmatter nests two levels (``metadata`` maps strings to strings).
MAX_FRONTMATTER_DEPTH = 16

MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_COMPATIBILITY = 500
# SEP-2640 reserves this key prefix inside ``metadata`` for the protocol itself.
RESERVED_METADATA_PREFIX = "io.modelcontextprotocol/"

FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


def published_name(skill_name: str | None) -> str:
	"""The spec name of a Skill record: Huf names are often snake_case, the spec wants hyphens."""
	return (skill_name or "").strip().replace("_", "-")


def name_error(name: str) -> str | None:
	"""Why ``name`` is not a spec-valid skill name, or None."""
	if not name:
		return "the skill name is empty"
	if len(name) > MAX_NAME or not SKILL_NAME.fullmatch(name):
		return (
			"the published name must be lowercase letters, digits and single hyphens, "
			f"at most {MAX_NAME} characters (underscores are written as hyphens)"
		)
	return None


def validate_frontmatter(metadata: dict, directory_name: str) -> None:
	"""Raise ``ValueError`` unless ``metadata`` is valid frontmatter for ``directory_name``."""
	if not isinstance(metadata, dict) or not all(isinstance(key, str) for key in metadata):
		raise ValueError("frontmatter must be an object with string keys")
	name = metadata.get("name")
	if not isinstance(name, str) or len(name) > MAX_NAME or not SKILL_NAME.fullmatch(name):
		raise ValueError("invalid skill name")
	if name != directory_name:
		raise ValueError("skill name must match its directory")
	for field, maximum in (("description", MAX_DESCRIPTION), ("compatibility", MAX_COMPATIBILITY)):
		if field == "description" or field in metadata:
			value = metadata.get(field)
			if not isinstance(value, str) or not value.strip() or len(value) > maximum:
				raise ValueError(f"{field} must contain 1 to {maximum} characters")
	for field in ("license", "allowed-tools"):
		if field in metadata and not isinstance(metadata[field], str):
			raise ValueError(f"{field} must be a string")
	if "metadata" in metadata:
		values = metadata["metadata"]
		if not isinstance(values, dict) or not all(
			isinstance(key, str) and isinstance(value, str) for key, value in values.items()
		):
			raise ValueError("metadata must map strings to strings")


class FrontmatterLoader(yaml.SafeLoader):
	"""``SafeLoader`` for untrusted frontmatter: no anchors or aliases, nesting capped.

	Aliases are refused while composing, before any node is shared or expanded, so a few hundred
	bytes of nested aliases cannot become gigabytes (the "billion laughs" shape). The depth cap
	keeps the recursive composer and constructor far below Python's recursion limit.
	"""

	def __init__(self, stream) -> None:
		super().__init__(stream)
		self._depth = 0

	def compose_node(self, parent, index):
		if self.check_event(yaml.AliasEvent):
			raise yaml.YAMLError("YAML aliases are not allowed in frontmatter")
		event = self.peek_event()
		if getattr(event, "anchor", None):
			raise yaml.YAMLError("YAML anchors are not allowed in frontmatter")
		self._depth += 1
		try:
			if self._depth > MAX_FRONTMATTER_DEPTH:
				raise yaml.YAMLError(f"frontmatter is nested more than {MAX_FRONTMATTER_DEPTH} levels deep")
			return super().compose_node(parent, index)
		finally:
			self._depth -= 1


def load_frontmatter_yaml(block: str):
	"""Parse a frontmatter block with ``FrontmatterLoader``. Raises ``ValueError`` on any problem."""
	if len(block.encode("utf-8", "replace")) > MAX_FRONTMATTER_BYTES:
		raise ValueError(f"frontmatter is over {MAX_FRONTMATTER_BYTES // 1024} KB")
	try:
		data = yaml.load(block, Loader=FrontmatterLoader)  # noqa: S506 - restricted SafeLoader subclass
	except yaml.YAMLError as error:
		raise ValueError(f"invalid YAML frontmatter: {error}") from None
	except RecursionError:
		raise ValueError("frontmatter is nested too deeply") from None
	_check_serialised_size(data)
	return data


def _check_serialised_size(data) -> None:
	try:
		size = len(json.dumps(data, default=str, ensure_ascii=False))
	except (TypeError, ValueError):
		return  # not JSON at all: the callers' own checks refuse it
	except RecursionError:
		raise ValueError("frontmatter is nested too deeply") from None
	if size > MAX_FRONTMATTER_SERIALISED:
		raise ValueError(f"frontmatter is too large once parsed (over {MAX_FRONTMATTER_SERIALISED // 1024} KB)")


def split_skill_md(text: str) -> tuple[dict, str]:
	"""Split SKILL.md into (frontmatter mapping, body). Raises ``ValueError`` when malformed."""
	match = FRONTMATTER.match(text)
	if match is None:
		raise ValueError("SKILL.md requires YAML frontmatter")
	metadata = load_frontmatter_yaml(match.group(1))
	if not isinstance(metadata, dict):
		raise ValueError("frontmatter must be a mapping")
	return metadata, text[match.end() :]
