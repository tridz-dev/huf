"""Small edits to a page tree. Pure: works on a copy, and either every operation applies or none does."""

from __future__ import annotations

import copy
import html
import re
from collections.abc import Callable, Mapping
from typing import Any

from huf.ai.deskai.builder_authoring import schema
from huf.ai.deskai.builder_authoring.compile import block_problems, compile_sections, refuse_broken, walk
from huf.ai.deskai.builder_authoring.data import normalize_source
from huf.ai.deskai.builder_authoring.data.blocks import namespace, used, view
from huf.ai.deskai.builder_authoring.errors import SpecError
from huf.ai.deskai.builder_authoring.read import cut, find, plain, section_name
from huf.ai.deskai.builder_authoring.validator import DETAIL_KINDS, LIST_KINDS, ValidateContext, check_section

MAX_OPS = 20
OPS: dict[str, tuple[set[str], set[str]]] = {  # op -> (required keys, optional keys)
	"set_text": {"block", "text"},
	"set_style": {"block", "style"},
	"set_attr": {"block", "name", "value"},
	"insert_section": {"section"},
	"move_section": {"block", "after"},
	"remove_section": {"block"},
	"replace_section": {"block", "section"},
}
OPS = {name: (needed, {"set_style": {"device"}, "insert_section": {"after", "source"}, "replace_section": {"source"}}.get(name, set())) for name, needed in OPS.items()}
DEVICES = {"desktop": "baseStyles", "tablet": "tabletStyles", "mobile": "mobileStyles"}
ATTRIBUTES = ("href", "src", "alt", "title", "target", "loading", "aria-label")
VOID = frozenset({"img", "input", "hr", "br", "video", "audio"})
PROPERTY = re.compile(r"^((hover|focus|active|focus-visible|focus-within):)?[a-z][a-zA-Z]{1,40}$")
VALUE = re.compile(r"^[^;{}<>\\\"\x00-\x1f]{1,200}$")
SHORTHANDS = {
	"padding": "paddingTop, paddingRight, paddingBottom, paddingLeft",
	"margin": "marginTop, marginRight, marginBottom, marginLeft",
	"border": "borderTopWidth, borderTopStyle, borderTopColor and the other sides",
	"borderRadius": "borderTopLeftRadius and the other corners",
	"background": "backgroundColor",
	"font": "fontFamily, fontSize, fontWeight",
	"gap": "rowGap, columnGap",
	"overflow": "overflowX, overflowY",
}
UNITLESS = re.compile(r"^(lineHeight|fontWeight|opacity|zIndex|order|flexGrow|flexShrink|flex|scale|columnCount|gridColumn.*|gridRow.*|aspectRatio|orphans|widows)$")
SECTION_OPS = frozenset({"insert_section", "move_section", "remove_section", "replace_section"})


class Patch:
	"""Applies operations to a private copy of the tree and describes each change."""

	def __init__(
		self,
		tree: list[dict],
		compile_one: Callable[[dict, int, Mapping | None, str], dict],
		source: Mapping | None = None,
		named: Mapping[str, Mapping] | None = None,
		route: str = "",
	):
		self.tree = copy.deepcopy(tree)
		self.compile_one = compile_one
		self.source, self.route = source, route
		self.named: dict[str, Mapping] = dict(named or {})  # added sources of the page, new ones included
		self.ctx = ValidateContext()
		self.diff: list[dict[str, Any]] = []
		self.path = ""

	@property
	def sections(self) -> list[dict]:
		return self.tree[0].setdefault("children", [])

	def error(self, key: str, code: str, message: str, fix: str | None = None, allowed: Any = None) -> None:
		self.ctx.error(f"{self.path}.{key}" if key else self.path, code, message, fix, allowed)

	def run(self, ops: Any) -> list[dict]:
		if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_OPS:
			self.ctx.error("ops", "wrong_type", f"ops must be a list of 1 to {MAX_OPS} operations.")
			self.ctx.raise_if_any()
		if not self.tree:
			self.ctx.error("page", "empty_page", "This page has no content to edit.")
			self.ctx.raise_if_any()
		for i, op in enumerate(ops):
			self.path = f"ops[{i}]"
			if self._shape(op):
				getattr(self, op["op"])(op)
		self.ctx.raise_if_any()
		return self.tree

	def _shape(self, op: Any) -> bool:
		if not isinstance(op, Mapping):
			self.error("", "wrong_type", 'An operation is an object like {"op": "set_text", "block": "h1a2", "text": "..."}.')
			return False
		if not self.ctx.choice(f"{self.path}.op", op.get("op"), OPS, "operation"):
			return False
		needed, optional = OPS[op["op"]]
		given = set(op) - {"op"}
		for key in sorted(needed - given):
			self.error(key, "missing", f"{op['op']} needs {key}.")
		for key in sorted(map(str, given - needed - optional)):
			self.error(key, "unknown_key", f"{op['op']} does not take {key}.", None, sorted(needed | optional))
		return needed <= given <= needed | optional

	# ------------------------------------------------------------------ addressing
	def _block(self, ref: Any, key: str = "block") -> dict | None:
		block, several = find(self.tree, ref)
		if block is None and several:
			self.error(key, "ambiguous_block", f"{ref!r} matches several blocks.", "Use more characters.", several[:10])
		elif block is None:
			self.error(key, "unknown_block", f"No block {ref!r} on this page.", "Read the page again for current ids.")
		return block

	def _section(self, ref: Any, key: str = "block") -> int | None:
		block = self._block(ref, key)
		if block is None:
			return None
		for i, section in enumerate(self.sections):
			if section is block:
				return i
		inside = next((s for s in self.sections if any(b is block for b in walk([s]))), None)
		fix = f"Its section is {inside.get('blockId')!r}." if inside else None
		self.error(key, "not_a_section", f"{ref!r} is not a section.", fix)
		return None

	def _note(self, block: Mapping, what: str, before: Any, after: Any) -> None:
		self.diff.append({"op": self.path, "block": block.get("blockId"), "what": what, "before": before, "after": after})

	# ------------------------------------------------------------------ block edits
	def set_text(self, op: Mapping) -> None:
		block, text = self._block(op["block"]), op["text"]
		if not isinstance(text, str) or not text.strip():
			self.error("text", "wrong_type", "text must be non-empty text. To drop a section use remove_section.")
			return
		problem = schema.text_problem(text)
		if problem:
			self.error("text", *problem)
			return
		if block is None:
			return
		if _bound(block, "innerHTML"):
			self.error("block", "bound_block", "This text comes from a record. Change the record, not the page.")
		elif block.get("children") or block.get("element") in VOID:
			inner = [b.get("blockId") for b in walk(block.get("children") or []) if plain(b.get("innerHTML"))]
			self.error("block", "no_text", "This block holds no text of its own.", "Use one of the blocks inside it.", inner[:10])
		else:
			before = plain(block.get("innerHTML"))
			block["innerHTML"] = html.escape(text.strip()).replace("\n", "<br>")
			self._note(block, "text", cut(before, 120), cut(plain(text), 120))

	def set_style(self, op: Mapping) -> None:
		block, style, device = self._block(op["block"]), op["style"], op.get("device", "desktop")
		known = self.ctx.choice(f"{self.path}.device", device, DEVICES, "device")
		if not isinstance(style, Mapping) or not 1 <= len(style) <= 30:
			self.error("style", "wrong_type", 'style must be an object like {"color": "#112233"}; null removes a property.')
			return
		good = {}
		for prop, value in style.items():
			if self._style_ok(prop, value):
				good[prop] = value
		if block is None or not known or not good:
			return
		target = dict(block.get(DEVICES[device]) or {})
		before = {prop: target.get(prop) for prop in good}
		for prop, value in good.items():
			if value is None:
				target.pop(prop, None)
			else:
				target[prop] = value
		block[DEVICES[device]] = target
		self._note(block, f"{device} style", before, good)

	def _style_ok(self, prop: Any, value: Any) -> bool:
		key = f"style.{prop}"
		if not isinstance(prop, str) or not PROPERTY.fullmatch(prop):
			fix = re.sub(r"-+([a-z])", lambda m: m.group(1).upper(), str(prop).strip("-"))
			self.error(key, "bad_property", f"{prop!r} is not a camelCase CSS property.", f"Use {fix!r}." if fix != prop else None)
			return False
		if value is None:
			return True
		name = prop.split(":")[-1]
		if name in SHORTHANDS:
			self.error(key, "shorthand", f"{name} is a shorthand; mixed with longhands it can flip.", f"Use {SHORTHANDS[name]}.")
			return False
		if name in ("behavior", "content") or not isinstance(value, str) or not VALUE.fullmatch(value):
			self.error(key, "bad_value", f"{prop} needs a plain CSS value as text, up to 200 characters.")
			return False
		lowered = value.lower()
		if schema.JINJA.search(value) or "url(" in lowered or "expression(" in lowered or "javascript:" in lowered:
			self.error(key, "bad_value", f"{prop} cannot load addresses or code.")
			return False
		if value.count("(") != value.count(")") or value.count("'") % 2:
			self.error(key, "bad_value", f"{prop} has unbalanced brackets or quotes.")
			return False
		if re.fullmatch(r"-?\d+(\.\d+)?", value) and float(value) and not UNITLESS.match(name):
			self.error(key, "missing_unit", f"{prop} needs a unit.", f"Use '{value}px'.")
			return False
		return True

	def set_attr(self, op: Mapping) -> None:
		block, name, value = self._block(op["block"]), op["name"], op["value"]
		if not self.ctx.choice(f"{self.path}.name", name, ATTRIBUTES, "attribute"):
			return
		problem = None
		if name in ("href", "src"):
			problem = schema.url_problem(value, image=name == "src")
		elif not isinstance(value, str) or len(value) > 300:
			problem = ("wrong_type", f"{name} must be text of up to 300 characters.")
		elif (name, value) not in (("target", "_blank"), ("target", "_self")) and name == "target":
			problem = ("unknown_value", "target must be _blank or _self.")
		elif name == "loading" and value not in ("lazy", "eager"):
			problem = ("unknown_value", "loading must be lazy or eager.")
		else:
			problem = schema.text_problem(value)
		if problem:
			self.error("value", *problem)
		if problem or block is None:
			return
		needs = {"href": ("a",), "target": ("a",), "src": ("img",), "alt": ("img",), "loading": ("img",)}.get(name)
		if needs and block.get("element") not in needs:
			self.error("block", "wrong_element", f"{name} belongs on a <{needs[0]}> block; this is <{block.get('element')}>.")
			return
		if _bound(block, name):
			self.error("block", "bound_block", f"{name} comes from a record. Change the record, not the page.")
			return
		where = "customAttributes" if name.startswith("aria-") else "attributes"
		target = dict(block.get(where) or {})
		before, target[name] = target.get(name), value
		if (name, value) == ("target", "_blank"):
			target["rel"] = "noopener"
		block[where] = target
		self._note(block, name, before, value)

	# ------------------------------------------------------------------ section edits
	def _source(self, op: Mapping, kind: str, leaving: Mapping | None) -> tuple[Mapping | None, str] | None:
		"""(source, namespace) for a new section: its own, else that of the section it replaces, else the page's."""
		if isinstance(op["section"], Mapping) and op["section"].get("source"):
			self.error("section.source", "misplaced_source", "source belongs on the operation, next to section.")
			return None
		if op.get("source") is None:
			for name, source in self.named.items():
				if leaving is not None and used(name, leaving):
					return source, name
			return self.source, ""
		self.ctx.aliases["source"] = f"{self.path}.source"
		try:
			source = normalize_source(op["source"], self.ctx, detail=kind in DETAIL_KINDS, route=self.route)
		finally:
			del self.ctx.aliases["source"]
		if source is None:
			return None
		if source["mode"] == "detail" and not source["param"]:
			self.error("source", "route_variable", f"A {kind} section needs a page whose route has one variable.")
			return None
		return source, namespace(source)

	def _compiled(self, op: Mapping, at: int, *, leaving: Mapping | None = None) -> dict | None:
		raw = op["section"]
		others = [s for s in self.sections if s is not leaving]
		count, path = self.ctx.attempts, f"{self.path}.section"
		schema.scan_text(raw, path, self.ctx)
		if op.get("source") is not None:
			schema.scan_text(op["source"], f"{self.path}.source", self.ctx)
		kind = str(raw.get("kind")) if isinstance(raw, Mapping) else ""
		found = self._source(op, kind, leaving)
		if found is None:
			return None
		source, name = found
		if source is None and kind in LIST_KINDS | DETAIL_KINDS:
			self.error(
				"section", "needs_source", "This section needs a source of records, and the page has none for it.",
				'Add "source" to this operation, with doctype, fields and public_filter.',
			)  # fmt: skip
			return None
		self.ctx.source = view(source, name)
		used_ids = {(s.get("customAttributes") or {}).get("id") for s in others} - {None}
		section = check_section(raw, self.ctx, path, used_ids)
		if section is None or self.ctx.attempts > count:
			return None
		label = section.get("count_label")
		if source and label and (name or label not in (source.get("count_labels") or [])):
			# the count is written by the data script, so a new label is a new query beside the page's own
			source = {**source, "count_labels": [label]}
			name = namespace(source)
		block = self.compile_one(section, at, source, name)
		refuse_broken(block_problems([block], source))
		if name and used(name, block):
			self.named[name] = source
		elif op.get("source") is not None:
			self.error("source", "unused_source", f"A {kind} section shows no records.", "Remove source.")
			return None
		taken = {b.get("blockId") for s in others for b in walk([s])}
		if taken & {b.get("blockId") for b in walk([block])}:
			self.error("section.id", "duplicate_id", "A section made from this id is already on the page.", "Give another id.")
			return None
		return block

	def insert_section(self, op: Mapping) -> None:
		if op.get("after") is not None:
			after = self._section(op["after"], "after")
			at = None if after is None else after + 1
		else:
			last = self.sections[-1] if self.sections else None
			at = len(self.sections) - (1 if last and _kind(last) == "footer" else 0)
		block = self._compiled(op, at or 0)
		if block is not None and at is not None:
			self.sections.insert(at, block)
			self._note(block, "section added", None, section_name(block))

	def replace_section(self, op: Mapping) -> None:
		at = self._section(op["block"])
		old = None if at is None else self.sections[at]
		raw = op["section"]
		if old is not None and isinstance(raw, Mapping) and raw.get("id") is None and _kind(old) == raw.get("kind"):
			raw = {**raw, "id": (old.get("customAttributes") or {}).get("id")}
		block = self._compiled({**op, "section": raw}, at or 0, leaving=old)
		if block is not None and at is not None:
			self.sections[at] = block
			self._note(block, "section replaced", section_name(old), section_name(block))

	def move_section(self, op: Mapping) -> None:
		at = self._section(op["block"])
		after = self._section(op["after"], "after") if op["after"] is not None else -1
		if at is None or after is None:
			return
		if at == after:
			self.error("after", "same_section", "A section cannot be moved after itself.")
			return
		block = self.sections.pop(at)
		to = after + 1 if after < at else after
		self.sections.insert(to, block)
		self._note(block, "section moved", at + 1, to + 1)

	def remove_section(self, op: Mapping) -> None:
		at = self._section(op["block"])
		if at is None:
			return
		if len(self.sections) == 1:
			self.error("block", "last_section", "A page needs at least one section.", "Use replace_section.")
			return
		block = self.sections.pop(at)
		self._note(block, "section removed", section_name(block), None)


def _bound(block: Mapping, prop: str) -> bool:
	bindings = [*(block.get("dynamicValues") or []), block.get("dataKey") or {}]
	return any(isinstance(b, Mapping) and b.get("key") and b.get("property") == prop for b in bindings)


def _kind(section: Mapping) -> str:
	return str((section.get("customAttributes") or {}).get("data-section") or "").split(":")[0]


def apply(
	tree: list[dict],
	ops: Any,
	*,
	page_key: str,
	look: Any,
	source: Mapping | None = None,
	named: Mapping[str, Mapping] | None = None,
	page: Mapping | None = None,
) -> tuple[list[dict], list[dict[str, Any]], dict[str, Mapping]]:
	"""(new tree, diff, sources by namespace that the new tree uses). Raises SpecError with every problem; the given
	tree is never changed. ``source`` is the page's own, ``named`` are those added to it before."""

	def compile_one(section: dict, index: int, own: Mapping | None, name: str) -> dict:
		return compile_sections([section], page_key, look, own, page or {}, index, name)[0]

	patch = Patch(tree, compile_one, source, named, str((page or {}).get("route") or ""))
	after = patch.run(ops)
	return after, patch.diff, {name: own for name, own in patch.named.items() if used(name, after)}


__all__ = ["MAX_OPS", "OPS", "SECTION_OPS", "SpecError", "apply"]
