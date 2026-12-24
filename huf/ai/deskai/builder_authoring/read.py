"""Token-cheap text outline of a page tree, about 4 KB, with short block ids that patch() accepts."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.builder_authoring.compile import STYLE_MAPS, walk

BUDGET, BLOCK_BUDGET = 4096, 8192
MIN_PREFIX = 4


def prefixes(tree: list[dict]) -> dict[str, str]:
	"""blockId -> its shortest unique prefix (at least MIN_PREFIX characters)."""
	ids = sorted({str(block.get("blockId")) for block in walk(tree)})
	out = {}
	for i, name in enumerate(ids):
		shared = 0
		for other in ids[max(i - 1, 0) : i] + ids[i + 1 : i + 2]:
			same = 0
			while same < min(len(name), len(other)) and name[same] == other[same]:
				same += 1
			shared = max(shared, same)
		out[name] = name[: max(shared + 1, MIN_PREFIX)]
	return out


def plain(value: Any) -> str:
	"""Readable text of an innerHTML value."""
	return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def cut(text: str, most: int) -> str:
	return text if len(text) <= most else text[: most - 3].rstrip() + "..."


def section_name(block: Mapping[str, Any]) -> str:
	custom = block.get("customAttributes") or {}
	kind = custom.get("data-section") or block.get("blockName") or "section"
	return f"{kind} #{custom['id']}" if custom.get("id") else str(kind)


def _facts(block: Mapping[str, Any], width: int) -> str:
	parts = []
	for binding in block.get("dynamicValues") or []:
		if isinstance(binding, Mapping):
			parts.append(f"{binding.get('property')}<-{binding.get('key')}")
	if block.get("isRepeaterBlock"):
		parts.append(f"repeats {(block.get('dataKey') or {}).get('key')}")
	if block.get("visibilityCondition"):
		condition = block["visibilityCondition"]
		parts.append(f"if {condition.get('key') if isinstance(condition, Mapping) else condition}")
	if block.get("extendedFromComponent"):
		parts.append("component")
	attributes = block.get("attributes") or {}
	for name in ("href", "src", "alt"):
		if attributes.get(name):
			parts.append(f"{name}={cut(str(attributes[name]), width)}")
	text = plain(block.get("innerHTML"))
	if text:
		parts.append(f'"{cut(text, width)}"')
	return " ".join(parts)


def _lines(block: Mapping[str, Any], short: dict[str, str], depth: int, width: int, headings: bool) -> list[str]:
	facts = _facts(block, width)
	element = str(block.get("element") or "div")
	show = bool(facts) and (not headings or element in ("h1", "h2"))
	out = [f"{'  ' * depth}{short[str(block.get('blockId'))]} {element} {facts}"] if show else []
	for child in block.get("children") or []:
		out += _lines(child, short, depth + (1 if show else 0), width, headings)
	return out


def outline(tree: list[dict], budget: int = BUDGET) -> str:
	"""One line per section and per block that carries content; plain containers are skipped."""
	if not tree:
		return "(empty page)"
	short = prefixes(tree)
	text = ""
	for width, headings in ((80, False), (40, False), (24, False), (60, True)):
		lines = []
		for section in tree[0].get("children") or []:
			lines.append(f"{short[str(section.get('blockId'))]} [{section_name(section)}] {_facts(section, width)}".rstrip())
			for child in section.get("children") or []:
				lines += _lines(child, short, 1, width, headings)
		if headings:
			lines.append("(shortened: read one block to see all of it)")
		text = "\n".join(lines)
		if len(text.encode()) <= budget:
			return text
	return text.encode()[: budget - 4].decode(errors="ignore").rsplit("\n", 1)[0] + "\n..."


def find(tree: list[dict], ref: Any) -> tuple[dict | None, list[str]]:
	"""(block, []) for an id, a unique id prefix or a section's #id; otherwise (None, matching ids)."""
	if not isinstance(ref, str) or not ref.strip():
		return None, []
	ref = ref.strip().lstrip("#")
	hits: dict[str, dict] = {}
	for block in walk(tree):
		name = str(block.get("blockId"))
		if name == ref:
			return block, []
		if len(ref) >= MIN_PREFIX and name.startswith(ref):
			hits[name] = block
	for section in tree[0].get("children") or [] if tree else []:
		if (section.get("customAttributes") or {}).get("id") == ref:
			return section, []
	if len(hits) == 1:
		return next(iter(hits.values())), []
	return None, sorted(hits)


def block_detail(tree: list[dict], block: dict) -> dict[str, Any]:
	"""One block with its styles, and the outline of what is inside it."""
	short = prefixes(tree)
	out: dict[str, Any] = {
		"block": block.get("blockId"),
		"element": block.get("element"),
		"text": cut(plain(block.get("innerHTML")), 2000),
		"attributes": block.get("attributes") or {},
	}
	for key in STYLE_MAPS:
		if block.get(key):
			out[key] = block[key]
	lines = []
	for child in block.get("children") or []:
		lines += _lines(child, short, 0, 120, False)
	inside = "\n".join(lines)
	out["inside"] = inside if len(inside.encode()) <= BLOCK_BUDGET else inside[:BLOCK_BUDGET].rsplit("\n", 1)[0] + "\n..."
	return out
