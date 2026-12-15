"""Pure core for narrow, allowlisted Studio draft patches and the compact page tree read.

No Frappe access here: callers load and save the page. Every function works on copies, so a
rejected patch never leaves a half-applied tree. Allowed ops: set_prop, set_style (token values
only), set_text, set_filter, remove, insert (static block kinds from the authoring registry).
Scripts, raw HTML, raw colors, event handlers and ``{{ }}`` expressions are rejected.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError

MAX_OPS = 20
MAX_TEXT = 2000
MAX_PROP_VALUE = 500
MAX_DEPTH = 24
MAX_BLOCKS = 600
MAX_TREE_BYTES = 512_000
TREE_BUDGET = 4096

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,100}$")
PROP_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,40}$")
FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,60}$")
DENIED_PROPS = frozenset(
	{"script", "html", "innerhtml", "outerhtml", "srcdoc", "dangerouslysetinnerhtml", "style", "class", "is"}
)
FORBIDDEN_CONTENT = re.compile(
	r"<\s*/?\s*[a-zA-Z!][^>]*>|<|>|javascript\s*:|data\s*:|vbscript\s*:|<script|\bon\w+\s*=|\bexpression\s*\(",
	re.I,
)
# A whole value may be one thin accessor like {{ source.data }}; anything else with braces is rejected.
THIN_ACCESSOR = re.compile(r"^\{\{\s*[A-Za-z_]\w*(?:\.[A-Za-z_]\w*|\[\d{1,3}\])*\s*\}\}$")

COLOR_PROPS = frozenset(
	{
		"color",
		"backgroundColor",
		"borderColor",
		"borderTopColor",
		"borderBottomColor",
		"borderLeftColor",
		"borderRightColor",
		"outlineColor",
		"fill",
		"stroke",
		"caretColor",
		"textDecorationColor",
	}
)
LAYOUT_PROPS = frozenset(
	{
		"display",
		"flexDirection",
		"flexWrap",
		"alignItems",
		"justifyContent",
		"textAlign",
		"gap",
		"rowGap",
		"columnGap",
		"padding",
		"paddingTop",
		"paddingBottom",
		"paddingLeft",
		"paddingRight",
		"margin",
		"marginTop",
		"marginBottom",
		"marginLeft",
		"marginRight",
		"width",
		"minWidth",
		"maxWidth",
		"height",
		"minHeight",
		"maxHeight",
		"flex",
		"fontSize",
		"fontWeight",
		"lineHeight",
		"borderRadius",
		"borderWidth",
		"borderStyle",
		"border",
		"borderTop",
		"borderBottom",
		"opacity",
		"overflow",
		"position",
		"textTransform",
		"whiteSpace",
	}
)
STYLE_PROPS = COLOR_PROPS | LAYOUT_PROPS
STYLE_KEYWORDS = frozenset(
	{
		"auto",
		"none",
		"flex",
		"grid",
		"block",
		"inline",
		"inline-flex",
		"row",
		"column",
		"wrap",
		"nowrap",
		"center",
		"start",
		"end",
		"flex-start",
		"flex-end",
		"space-between",
		"space-around",
		"stretch",
		"left",
		"right",
		"solid",
		"dashed",
		"normal",
		"bold",
		"hidden",
		"visible",
		"relative",
		"static",
		"uppercase",
		"lowercase",
		"capitalize",
		"inherit",
		"initial",
		"100%",
	}
)
LENGTH = re.compile(r"^-?\d{1,4}(?:\.\d{1,3})?(?:px|rem|em|%|vh|vw|ch)?$")
TOKEN = re.compile(r"^var\(--[a-z][a-z0-9-]{0,60}\)$")
BREAKPOINTS = {"base": "baseStyles", "mobile": "mobileStyles", "tablet": "tabletStyles"}
FILTER_OPERATORS = frozenset(
	{"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "is", "between"}
)
OPS = ("set_prop", "set_style", "set_text", "set_filter", "remove", "insert")
OP_KEYS = {
	"set_prop": ({"op", "target", "prop", "value"}, set()),
	"set_style": ({"op", "target", "style"}, {"breakpoint"}),
	"set_text": ({"op", "target", "text"}, set()),
	"set_filter": ({"op", "resource", "field", "operator", "value"}, set()),
	"remove": ({"op", "target"}, set()),
	"insert": ({"op", "parent", "kind", "spec"}, {"index"}),
}


# ------------------------------------------------------------------ tree helpers
def valid_tree(blocks: Any, depth: int = 0) -> bool:
	return (
		isinstance(blocks, list)
		and depth <= MAX_DEPTH
		and all(
			isinstance(block, dict) and ("children" not in block or valid_tree(block["children"], depth + 1))
			for block in blocks
		)
	)


def walk(blocks: list):
	for block in blocks:
		yield block
		children = block.get("children")
		if isinstance(children, list):
			yield from walk(children)


def find_block(blocks: list, component_id: Any) -> tuple[dict, list, int]:
	"""Return (block, parent_children_list, index); the id must match exactly one block."""
	if not isinstance(component_id, str) or not ID_RE.match(component_id):
		raise ContractError("target must be a componentId string")
	hits = []

	def visit(siblings: list):
		for index, block in enumerate(siblings):
			if block.get("componentId") == component_id:
				hits.append((block, siblings, index))
			if isinstance(block.get("children"), list):
				visit(block["children"])

	visit(blocks)
	if len(hits) != 1:
		raise ContractError(f"componentId {component_id!r} must identify exactly one block (found {len(hits)})")
	return hits[0]


def validate_tree(blocks: list) -> None:
	"""Structural checks run on the result of every patch."""
	if not valid_tree(blocks):
		raise ContractError("resulting tree is invalid or nested too deeply")
	if len(blocks) != 1 or blocks[0].get("originalElement") != "body":
		raise ContractError("a Studio page must keep exactly one root block with originalElement 'body'")
	ids = [b.get("componentId") for b in walk(blocks)]
	if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
		raise ContractError("every block needs a unique componentId")
	if len(ids) > MAX_BLOCKS:
		raise ContractError("page would exceed the block limit")
	if len(json.dumps(blocks, separators=(",", ":"))) > MAX_TREE_BYTES:
		raise ContractError("page would exceed the size limit")


# ------------------------------------------------------------------ value validators
def _plain_string(value: Any, name: str, limit: int) -> str:
	if not isinstance(value, str) or len(value) > limit or FORBIDDEN_CONTENT.search(value):
		raise ContractError(f"{name} must be bounded plain text without HTML, script or URL schemes")
	if ("{{" in value or "}}" in value) and not THIN_ACCESSOR.match(value.strip()):
		raise ContractError(f"{name} may only contain a thin accessor such as {{{{ source.data }}}}")
	return value


def check_text(value: Any) -> str:
	if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
		raise ContractError("text must be non-empty plain text of at most 2000 characters")
	if "{{" in value or "}}" in value or FORBIDDEN_CONTENT.search(value):
		raise ContractError("text must be plain text without HTML or expressions")
	return value


def check_prop_value(value: Any, prop: str) -> Any:
	if value is None or isinstance(value, bool):
		return value
	if isinstance(value, int | float):
		if isinstance(value, float) and value != value:  # noqa: PLR0124
			raise ContractError(f"{prop} must be a finite number")
		return value
	return _plain_string(value, f"value for {prop}", MAX_PROP_VALUE)


def check_style_value(prop: str, value: Any) -> str:
	if isinstance(value, int | float) and not isinstance(value, bool) and prop in {"opacity", "fontWeight", "flex"}:
		value = str(value)
	if not isinstance(value, str) or not value.strip() or len(value) > 120:
		raise ContractError(f"style {prop} needs a short string token value")
	tokens = value.split()
	if len(tokens) > 4:
		raise ContractError(f"style {prop} has too many parts")
	if prop in COLOR_PROPS:
		if len(tokens) != 1 or not TOKEN.match(tokens[0]):
			raise ContractError(f"style {prop} must be a design token like var(--ink-gray-8); raw colors are not allowed")
		return value.strip()
	for token in tokens:
		if not (TOKEN.match(token) or LENGTH.match(token) or token in STYLE_KEYWORDS):
			raise ContractError(
				f"style {prop} part {token!r} is not a length, keyword or var(--token); raw colors and functions are not allowed"
			)
	return " ".join(tokens)


# ------------------------------------------------------------------ ops
def validate_ops(ops: Any) -> list[dict[str, Any]]:
	"""Shape-check a list of ops (no page access)."""
	if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_OPS:
		raise ContractError(f"ops must be a list of 1 to {MAX_OPS} operations")
	clean = []
	for index, op in enumerate(ops):
		where = f"ops[{index}]"
		if not isinstance(op, Mapping) or op.get("op") not in OPS:
			raise ContractError(f"{where}.op must be one of {', '.join(OPS)}")
		required, optional = OP_KEYS[op["op"]]
		extra = set(op) - required - optional
		missing = required - set(op)
		if extra or missing:
			raise ContractError(
				f"{where} ({op['op']}) has "
				+ ("; ".join(filter(None, [missing and f"missing {sorted(missing)}", extra and f"unknown {sorted(extra)}"])))
			)
		clean.append(dict(op))
	return clean


def apply_patch(
	blocks: list,
	resources: list[dict] | None,
	ops: Any,
	*,
	field_ok: Callable[[str, str], bool] | None = None,
) -> tuple[list, list[dict], list[dict]]:
	"""Apply ``ops`` to copies of ``blocks`` and ``resources``; return (blocks, resources, diff)."""
	ops = validate_ops(ops)
	if not valid_tree(blocks):
		raise ContractError("Studio page blocks must be a tree of objects")
	tree = copy.deepcopy(blocks)
	rows = copy.deepcopy(resources or [])
	diff: list[dict] = []
	for index, op in enumerate(ops):
		try:
			diff.extend(_APPLY[op["op"]](tree, rows, op, field_ok))
		except ContractError as exc:
			raise ContractError(f"ops[{index}] {op['op']}: {exc}") from exc
	validate_tree(tree)
	return tree, rows, diff


def _set_prop(tree, rows, op, field_ok):
	block, _, _ = find_block(tree, op["target"])
	prop = op["prop"]
	if not isinstance(prop, str) or not PROP_RE.match(prop) or prop.lower() in DENIED_PROPS or prop.lower().startswith("on"):
		raise ContractError("prop name is not allowed")
	value = check_prop_value(op["value"], prop)
	props = block.setdefault("componentProps", {})
	if not isinstance(props, dict):
		raise ContractError("target componentProps is not an object")
	before = props.get(prop)
	if isinstance(before, dict | list):
		raise ContractError("existing prop value is structured and cannot be replaced")
	props[prop] = value
	return [_entry("set_prop", block, f"componentProps.{prop}", before, value)]


def _set_text(tree, rows, op, field_ok):
	block, _, _ = find_block(tree, op["target"])
	props = block.get("componentProps")
	if block.get("componentName") != "TextBlock" or not isinstance(props, dict) or not isinstance(props.get("text"), str):
		raise ContractError("target must be a TextBlock with a literal text value")
	if "{{" in props["text"] or FORBIDDEN_CONTENT.search(props["text"]):
		raise ContractError("dynamic or active content cannot be edited")
	before, props["text"] = props["text"], check_text(op["text"])
	return [_entry("set_text", block, "componentProps.text", before, props["text"])]


def _set_style(tree, rows, op, field_ok):
	block, _, _ = find_block(tree, op["target"])
	breakpoint_ = op.get("breakpoint", "base")
	if breakpoint_ not in BREAKPOINTS:
		raise ContractError("breakpoint must be base, mobile or tablet")
	style = op["style"]
	if not isinstance(style, Mapping) or not 1 <= len(style) <= 12:
		raise ContractError("style must be an object of 1 to 12 properties")
	key = BREAKPOINTS[breakpoint_]
	target = block.setdefault(key, {})
	if not isinstance(target, dict):
		raise ContractError(f"target {key} is not an object")
	out = []
	for prop, value in style.items():
		if prop not in STYLE_PROPS:
			raise ContractError(f"style property {prop!r} is not allowed")
		before = target.get(prop)
		if value is None:
			target.pop(prop, None)
			out.append(_entry("set_style", block, f"{key}.{prop}", before, None))
			continue
		target[prop] = check_style_value(prop, value)
		out.append(_entry("set_style", block, f"{key}.{prop}", before, target[prop]))
	return out


def _remove(tree, rows, op, field_ok):
	block, siblings, index = find_block(tree, op["target"])
	if block.get("originalElement") == "body" or siblings is tree:
		raise ContractError("the root block cannot be removed")
	del siblings[index]
	removed = sum(1 for _ in walk([block]))
	return [_entry("remove", block, "block", f"{block.get('componentName')} ({removed} block(s))", None)]


def _insert(tree, rows, op, field_ok):
	parent, _, _ = find_block(tree, op["parent"])
	children = parent.setdefault("children", [])
	if not isinstance(children, list):
		raise ContractError("parent children is not a list")
	if parent.get("componentName") not in {"div", "container"} or not parent.get("originalElement"):
		raise ContractError("parent must be an HTML container block")
	index = op.get("index", len(children))
	if type(index) is not int or not 0 <= index <= len(children):
		raise ContractError("index is outside the parent's children")
	new_blocks = compile_static_block(op["kind"], op["spec"], {b.get("componentId") for b in walk(tree)})
	children[index:index] = new_blocks
	return [_entry("insert", new_blocks[0], f"children[{index}] of {op['parent']}", None, op["kind"])]


def _set_filter(tree, rows, op, field_ok):
	name, field, operator, value = op["resource"], op["field"], op["operator"], op["value"]
	hits = [r for r in rows if r.get("resource_name") == name]
	if len(hits) != 1:
		raise ContractError(f"resource {name!r} must identify exactly one page resource")
	row = hits[0]
	if row.get("resource_type") != "Document List":
		raise ContractError("filters can only be changed on a Document List resource")
	if not isinstance(field, str) or not FIELD_RE.match(field):
		raise ContractError("field must be a fieldname")
	if field_ok is not None and not field_ok(row.get("document_type") or "", field):
		raise ContractError(f"field {field!r} is not a readable field of {row.get('document_type')}")
	filters = row.get("filters")
	try:
		filters = json.loads(filters) if isinstance(filters, str) and filters else (filters or {})
	except ValueError as exc:
		raise ContractError("existing resource filters are not valid JSON") from exc
	if not isinstance(filters, dict):
		raise ContractError("existing resource filters are not an object")
	before = filters.get(field)
	if value is None and operator == "remove":
		filters.pop(field, None)
		after = None
	else:
		if operator not in FILTER_OPERATORS:
			raise ContractError(f"operator must be one of {', '.join(sorted(FILTER_OPERATORS))} or 'remove'")
		if operator in {"in", "not in", "between"}:
			if not isinstance(value, list) or not 1 <= len(value) <= 20:
				raise ContractError(f"{operator} needs a list of 1 to 20 values")
			value = [_filter_scalar(v) for v in value]
		else:
			value = _filter_scalar(value)
		after = value if operator == "=" else [operator, value]
		filters[field] = after
	row["filters"] = json.dumps(filters, separators=(",", ":"), sort_keys=True)
	return [{"op": "set_filter", "target": f"resource:{name}", "path": f"filters.{field}", "before": before, "after": after}]


def _filter_scalar(value: Any) -> Any:
	if isinstance(value, bool) or isinstance(value, int | float):
		return value
	return _plain_string(value, "filter value", 200)


def compile_static_block(kind: Any, spec: Any, taken_ids: set) -> list[dict]:
	"""Compile a registry block kind that needs no bindings or actions; reject anything dynamic."""
	from huf.ai.deskai.studio_authoring.blocks import REGISTRY, top_level
	from huf.ai.deskai.studio_authoring.blocks.context import BlockCompileContext, BlockValidationContext

	if not isinstance(kind, str) or kind not in REGISTRY or top_level(kind) is None:
		raise ContractError(f"kind must be one of: {', '.join(sorted(k for k in REGISTRY if top_level(k)))}")
	module = REGISTRY[kind]

	def no_fields(_doctype):
		raise ContractError("this block kind needs data bindings; use the Studio app draft tool")

	vctx = BlockValidationContext(set(), {}, set(), {}, set(), no_fields)
	raw = {"kind": kind, **dict(spec)} if isinstance(spec, Mapping) else None
	if raw is None:
		raise ContractError("spec must be an object")
	try:
		normal = module.validate(raw, vctx)
	except ContractError as exc:
		raise ContractError(f"{kind}: {exc}") from exc
	for offset in range(1, 10_000):
		resources: list = []
		cctx = BlockCompileContext(
			plan={},
			page={},
			bindings={},
			actions={},
			navigation_style=None,
			has_header=False,
			header_primary=False,
			titles={},
			resources=resources,
			add_list_resource=lambda _b: (_ for _ in ()).throw(ContractError("block needs a data source")),
			add_count_resource=lambda _b: (_ for _ in ()).throw(ContractError("block needs a data source")),
			legacy_navigation=lambda: None,
			index=1000 + offset,
		)
		compiled = module.compile(normal, cctx)
		ids = {b.get("componentId") for b in walk(compiled)}
		if not ids & taken_ids and len(ids) == sum(1 for _ in walk(compiled)):
			break
	else:
		raise ContractError("could not allocate unique component ids")
	if resources or cctx.variables:
		raise ContractError("this block kind needs data resources; use the Studio app draft tool")
	for block in walk(compiled):
		_assert_static(block)
	return compiled


def _assert_static(block: Mapping) -> None:
	if block.get("componentEvents") or block.get("visibilityCondition") or "script" in block:
		raise ContractError("inserted blocks cannot carry events, conditions or scripts")
	text = json.dumps(block, ensure_ascii=False)
	if "{{" in text or re.search(r"<\s*/?\s*(script|iframe|object|embed)", text, re.I):
		raise ContractError("inserted blocks cannot carry expressions or raw HTML")
	for key in BREAKPOINTS.values():
		for prop, value in (block.get(key) or {}).items():
			if prop in COLOR_PROPS:
				check_style_value(prop, value)


def _entry(op: str, block: Mapping, path: str, before: Any, after: Any) -> dict:
	return {"op": op, "target": block.get("componentId"), "path": path, "before": _short(before), "after": _short(after)}


def _short(value: Any) -> Any:
	if isinstance(value, str) and len(value) > 120:
		return value[:117] + "..."
	return value


_APPLY = {
	"set_prop": _set_prop,
	"set_style": _set_style,
	"set_text": _set_text,
	"set_filter": _set_filter,
	"remove": _remove,
	"insert": _insert,
}


# ------------------------------------------------------------------ compact tree (S5)
def _scalar_props(props: Any, limit: int = 3) -> dict[str, Any]:
	if not isinstance(props, dict):
		return {}
	out: dict[str, Any] = {}
	for key, value in props.items():
		if isinstance(value, str):
			out[key] = value if len(value) <= 40 else value[:37] + "..."
		elif isinstance(value, bool | int | float) or value is None:
			out[key] = value
		if len(out) >= limit:
			break
	return out


def _node(block: dict, depth: int, cap: int, with_props: bool) -> dict[str, Any]:
	node: dict[str, Any] = {"id": str(block.get("componentId")), "n": str(block.get("componentName"))}
	if with_props:
		props = _scalar_props(block.get("componentProps"))
		if props:
			node["p"] = props
	children = block.get("children")
	if isinstance(children, list) and children:
		if depth <= 1:
			node["more"] = sum(1 for _ in walk(children))
		else:
			shown = [_node(c, depth - 1, cap, with_props) for c in children[:cap]]
			node["c"] = shown
			if len(children) > cap:
				node["more"] = sum(1 for _ in walk(children[cap:]))
	return node


def _size(value: Any) -> int:
	return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False))


def compact_tree(blocks: list, *, budget: int = TREE_BUDGET, depth: int | None = None) -> dict[str, Any]:
	"""Compact ``{id, n, p, c}`` tree within ``budget`` bytes; deeper levels become a ``more`` count."""
	total = sum(1 for _ in walk(blocks))
	max_depth = depth if depth else MAX_DEPTH
	for with_props in (True, False):
		for cap in (60, 30, 15, 8, 4, 2):
			for level in range(max_depth, 0, -1):
				roots = [_node(b, level, cap, with_props) for b in blocks]
				if _size(roots) <= budget:
					return {"blocks": total, "truncated": level < _max_depth(blocks, MAX_DEPTH + 1) or cap < 60 or not with_props, "tree": roots}
	roots = [{"id": str(b.get("componentId")), "n": str(b.get("componentName")), "more": total - 1} for b in blocks[:1]]
	return {"blocks": total, "truncated": True, "tree": roots}


HUF_COMPONENTS = frozenset({"huf_generic_actions", "huf_lending_controls"})


def classify_provenance(
	blocks: list, *, app_has_action_spec: bool = False, script: str = "", theme_script: str = ""
) -> dict[str, Any]:
	"""Flag a page as ``huf_authored`` (Huf-owned markers) or ``customized`` (no Huf markers).

	The only durable Huf markers today are Huf components in the tree, a Huf Studio Action Spec
	row for the app, and the theme script. Hand edits to a Huf page cannot be detected until the
	compiled plan hash is stored, so ``hand_edits_detectable`` is False.
	"""
	evidence = []
	if any(b.get("componentName") in HUF_COMPONENTS for b in walk(blocks)):
		evidence.append("huf_component")
	if app_has_action_spec:
		evidence.append("action_spec")
	script_text = (script or "").strip()
	if script_text and theme_script and script_text == theme_script.strip():
		evidence.append("theme_script")
	return {
		"provenance": "huf_authored" if evidence else "customized",
		"evidence": evidence,
		"script_customized": bool(script_text) and "theme_script" not in evidence,
		"hand_edits_detectable": False,
	}


def _max_depth(blocks: list, limit: int) -> int:
	best = 1
	for block in blocks:
		children = block.get("children")
		if isinstance(children, list) and children and limit > 1:
			best = max(best, 1 + _max_depth(children, limit - 1))
	return best
