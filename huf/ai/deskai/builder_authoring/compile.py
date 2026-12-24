"""Plan to Builder block tree: one body root, one child per section, deterministic ids. Pure."""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator, Mapping
from typing import Any

from huf.ai.deskai.builder_authoring import schema
from huf.ai.deskai.builder_authoring.data.blocks import rebind, view
from huf.ai.deskai.builder_authoring.errors import BuilderError

MAX_BLOCKS, MAX_TREE_BYTES = 1500, 1_000_000
STYLE_MAPS = ("baseStyles", "tabletStyles", "mobileStyles")
BLOCK_KEYS = frozenset(
	{
		"blockId", "blockName", "element", "originalElement", *STYLE_MAPS, "attributes", "customAttributes", "classes",
		"innerHTML", "children", "dynamicValues", "dataKey", "isRepeaterBlock", "visibilityCondition",
	}
)  # fmt: skip
FORBIDDEN_ELEMENTS = frozenset({"script", "style", "iframe", "object", "embed", "base", "meta", "link", "__raw_html__"})
CODE_IN_HTML = re.compile(  # only inside a tag: the words themselves are harmless copy
	r"<\s*/?\s*(script|style|iframe|object|embed|form|base|link|meta)\b|<[^<>]*[\s\"'/]on\w+\s*="
	r"|<[^<>]*\b(href|src|action)\s*=\s*[\"']?\s*(javascript|vbscript|data):",
	re.I,
)
ADDRESSES = frozenset({"href", "src", "darksrc", "srcset", "poster", "action", "data", "background"})
DATA_KEY = re.compile(r"^\w[\w.]*$")
PAGE_KEYS = {
	"list": re.compile(r"^(huf_[0-9a-f]{8}\.)?(records|has_records|no_records|record_count|count_text(_\d+)?)$"),
	"detail": re.compile(r"^(huf_[0-9a-f]{8}\.)?(count_text(_\d+)?|record\.(title|summary|body|image|url|(meta|fact)_\d+)|found|missing)$"),
}
ITEM_KEY = re.compile(r"^(title|summary|image|url|meta_\d+)$")


def block_id(page_key: str, semantic_path: str) -> str:
	return "h" + hashlib.sha1(f"{page_key}/{semantic_path}".encode()).hexdigest()[:10]  # noqa: S324 - id, not security


class CompileContext:
	"""What a section module's ``compile`` sees: ``design``, ``block``, ``source``, ``page`` and ``index``."""

	def __init__(self, page_key: str, design: Any, source: Mapping | None, page: Mapping, index: int = 0):
		self.design, self.source, self.page, self.index = design, source, page, index
		self._key = page_key

	def block(self, semantic_path: str, element: str, **kw: Any) -> dict[str, Any]:
		"""A Builder block. Keyword names are Builder's own block keys."""
		unknown = set(kw) - BLOCK_KEYS
		if unknown:
			raise ValueError(f"{semantic_path}: unknown block keys {sorted(unknown)}")
		out: dict[str, Any] = {"blockId": block_id(self._key, semantic_path), "element": element}
		for key in (*STYLE_MAPS, "attributes", "customAttributes"):
			out[key] = {name: value for name, value in (kw.pop(key, None) or {}).items() if value is not None}
		out["classes"] = list(kw.pop("classes", None) or [])
		out["children"] = [child for child in kw.pop("children", None) or [] if child]
		out.update({key: value for key, value in kw.items() if value is not None})
		return out


def compile_page(plan: Mapping[str, Any], page_key: str | None = None) -> list[dict[str, Any]]:
	"""The draft tree of a checked plan. The same plan always gives the same bytes."""
	from huf.ai.deskai.builder_authoring import design

	look = design.resolve(plan["design"])
	children = compile_sections(plan["sections"], page_key or plan["route"], look, plan["source"], plan)
	paper = look.tone("paper")
	root = {
		"blockId": "root",
		"blockName": "body",
		"element": "div",
		"originalElement": "body",
		"baseStyles": {
			"display": "flex", "flexDirection": "column", "alignItems": "center", "width": "100%", "minHeight": "100vh",
			"backgroundColor": paper["bg"], "color": paper["fg"], "fontFamily": look.face("body") if hasattr(look, "face") else look.font("body"),
		},
		"tabletStyles": {},
		"mobileStyles": {},
		"attributes": {},
		"customAttributes": {},
		"classes": [],
		"children": children,
	}  # fmt: skip
	tree = [root]
	refuse_broken(tree_problems(tree, plan["source"]))
	return tree


def compile_sections(
	sections: list[dict], page_key: str, look: Any, source: Any, page: Mapping, start: int = 0, namespace: str = ""
) -> list[dict]:
	"""One block per section. A section made for an added source binds to the data keys of its ``namespace``."""
	from huf.ai.deskai.builder_authoring.validator import registry

	ctx, kinds, out = CompileContext(page_key, look, source, page), registry(), []
	for i, section in enumerate(sections):
		ctx.index = start + i
		ctx.source = view(source, namespace, section.get("count_label"))
		block = kinds[section["kind"]].compile(section, ctx)
		if ctx.source:
			rebind(block, ctx.source)
		out.append(block)
	return out


def refuse_broken(problems: list[str]) -> None:
	"""A problem here is a defect of the engine, not of the caller's spec; nothing has been written yet."""
	if problems:
		raise BuilderError("compile_failed", "The compiled page is not valid: " + "; ".join(problems[:5]))


def walk(blocks: list[dict]) -> Iterator[dict]:
	for block in blocks:
		if isinstance(block, dict):
			yield block
			yield from walk(block.get("children") or [])


def tree_problems(tree: list[dict], source: Mapping | None = None) -> list[str]:
	"""Contract checks on a whole compiled tree."""
	if len(tree) != 1 or tree[0].get("originalElement") != "body":
		return ["the page needs exactly one body root"]
	return block_problems(tree, source)


def block_problems(blocks: list[dict], source: Mapping | None = None) -> list[str]:
	"""Contract checks on blocks this engine compiled: ids, keys, code, bindings, repeaters, size."""
	problems: list[str] = []
	ids = [block.get("blockId") for block in walk(blocks)]
	if len(set(ids)) != len(ids):
		problems.append("block ids are not unique")
	if len(ids) > MAX_BLOCKS:
		problems.append(f"{len(ids)} blocks; the most is {MAX_BLOCKS}")
	for block in blocks:
		_check_block(block, (source or {}).get("mode"), False, problems)
	return problems


def has_custom_code(tree: list[dict]) -> bool:
	"""Whether any block of a stored tree carries a script, whoever wrote it."""
	return any(_carries_code(block) for block in walk(tree))


def _carries_code(block: dict) -> bool:
	script = block.get("clientScript")
	if any(script.values()) if isinstance(script, dict) else script:
		return True
	if block.get("blockClientScript") or block.get("blockDataScript") or block.get("element") in FORBIDDEN_ELEMENTS:
		return True
	if CODE_IN_HTML.search(str(block.get("innerHTML") or "")):
		return True
	for key in ("attributes", "customAttributes"):
		values = block.get(key)
		for attr, value in (values if isinstance(values, dict) else {}).items():
			name = str(attr).lower()
			if name.startswith("on") or (name in ADDRESSES and schema.BAD_SCHEME.match(str(value or ""))):
				return True
	return False


def _check_block(block: dict, mode: str | None, in_item: bool, problems: list[str]) -> None:
	name = block.get("blockId")

	def bad(text: str) -> None:
		problems.append(f"{name}: {text}")

	if set(block) - BLOCK_KEYS:
		bad(f"unknown keys {sorted(set(block) - BLOCK_KEYS)}")
	if block.get("element") in FORBIDDEN_ELEMENTS:
		bad(f"element {block['element']} is not allowed")
	html = block.get("innerHTML") or ""
	if CODE_IN_HTML.search(html) or schema.JINJA.search(html):
		bad("code in text")
	for key in STYLE_MAPS:
		for prop, value in (block.get(key) or {}).items():
			if not isinstance(value, str) or value.count("(") != value.count(")") or re.search(r"[;{}<>]", value):
				bad(f"{key}.{prop} is not a plain CSS value")
	for key in ("attributes", "customAttributes"):
		for attr, value in (block.get(key) or {}).items():
			if attr.lower().startswith("on") or attr.lower() in ("style", "srcdoc", "formaction"):
				bad(f"attribute {attr} is not allowed")
			elif isinstance(value, str) and (
				schema.JINJA.search(value) or (attr.lower() in ADDRESSES and schema.BAD_SCHEME.match(value))
			):
				bad(f"unsafe value in {attr}")
	for key in [b.get("key") for b in block.get("dynamicValues") or []] + [
		(block.get("visibilityCondition") or {}).get("key") if block.get("visibilityCondition") else None
	]:
		if key is not None and not _known(key, mode, in_item):
			bad(f"nothing provides {key!r} here")
	repeats = bool(block.get("isRepeaterBlock"))
	children = block.get("children") or []
	if repeats:
		if in_item or not _known((block.get("dataKey") or {}).get("key"), mode, False):
			bad("a repeater needs the page's records")
		if len(children) != 1:
			bad("a repeater needs exactly one child")
	for child in children:
		_check_block(child, mode, in_item or repeats, problems)


def _known(key: Any, mode: str | None, in_item: bool) -> bool:
	if not isinstance(key, str) or not DATA_KEY.match(key):
		return False
	if in_item:
		return bool(ITEM_KEY.match(key))
	return bool(mode and PAGE_KEYS[mode].match(key))
