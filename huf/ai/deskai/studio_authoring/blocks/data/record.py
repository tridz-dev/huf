"""One record read from the route's parameter: title, facts and up to three related lists."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError, SchemaError
from huf.ai.deskai.studio_authoring.blocks._bound import bind_filter, binding_filter_fields
from huf.ai.deskai.studio_authoring.blocks._render import _HAIRLINE, _text, date_or_text
from huf.ai.deskai.studio_authoring.blocks._routes import param_js
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _label, _list, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks.data import data_table
from huf.ai.deskai.studio_authoring.blocks.empty_state import SPEC as EMPTY

KIND = "record"
_KINDS = ("text", "date", "badge")
_DATE_FIELDTYPES = {"Date", "Datetime"}
MAX_FACTS = 12
MAX_RELATED = 3
FACT = obj({"field": FIELD_NAME, "label": string(40), "kind": enum(_KINDS)}, ["field", "label"])
BACK = obj({"route": string(None, "route of the list page"), "label": string(40)}, ["route", "label"])
RELATED = obj(
	{
		"binding": BINDING_ID,
		"link_field": string(None, "Link field of that DocType that points at this record"),
		"title": string(80),
		"columns": array(data_table.COLUMN, 1, 6),
		"empty": EMPTY,
		"opens": data_table.OPENS,
		"load_more": data_table.LOAD_MORE,
	},
	["binding", "link_field", "title", "columns"],
)
SPEC = obj(
	{
		"kind": enum([KIND]),
		"binding": BINDING_ID,
		"title": string(80, "what one record is called, e.g. Customer"),
		"title_field": FIELD_NAME,
		"fields": array(FACT, 1, MAX_FACTS),
		"back": BACK,
		"related": array(RELATED, 0, MAX_RELATED),
	},
	["kind", "binding", "title", "title_field", "fields"],
	"One record from the page's route parameter, with related lists. Only on a route such as /customers/:customer.",
)


def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	at = [i for i, block in enumerate(blocks) if block["kind"] == KIND]
	if len(at) > 1:
		raise ContractError("A page can show at most one record")
	if at and at[0] != 0:
		raise ContractError("The record must be the first block on its page; it brings its own heading")


def nested(block: dict) -> list[dict]:
	return [_table(item) for item in block.get("related", [])]


def _table(item: dict) -> dict:
	return {"kind": data_table.KIND, **{key: value for key, value in item.items() if key != "link_field"}}


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = ctx.binding_rows.get(row["binding"])
	if binding is None:
		raise ContractError("Record references an unknown data source")
	errors: list[str] = []
	if "name" in binding_filter_fields(binding):
		errors.append("the record's data source must not filter name; the route selects the record")
	if row["title_field"] not in binding["fields"]:
		errors.append(f"title_field must be a field of the data source; valid: {', '.join(binding['fields'])}")
	result = {
		"kind": KIND, "binding": binding["id"], "title": _label(row["title"], 80), "title_field": row["title_field"],
		"fields": _facts(row["fields"], binding, ctx, errors),
	}  # fmt: skip
	if "back" in row:
		back = spec_object(row["back"], BACK)
		if back["route"] not in ctx.routes:
			errors.append(f"back {back['route']!r} is not a list page of this app; use one of: {', '.join(sorted(ctx.routes)) or 'none'}")
		result["back"] = {"route": back["route"], "label": _label(back["label"], 40)}
	related = []
	for index, item in enumerate(_list(row.get("related", []), 0, MAX_RELATED, "related lists")):
		try:
			related.append(_related(item, binding, ctx))
		except ContractError as exc:
			errors.append(f"related[{index}]: {exc}")
	used = [binding["id"], *(item["binding"] for item in related)]
	if len(set(used)) != len(used):
		errors.append("the record and each related list need their own data source")
	if errors:
		raise ContractError(errors[0]) if len(errors) == 1 else SchemaError([f"record: {error}" for error in errors])
	if related:
		result["related"] = related
	return result


def _facts(value: Any, binding: dict, ctx, errors: list[str]) -> list[dict]:
	meta, out = ctx.field_map(binding["doctype"]), []
	for item in _list(value, 1, MAX_FACTS, "record fields"):
		item = spec_object(item, FACT)
		kind = item.get("kind", "text")
		if item["field"] not in binding["fields"]:
			errors.append(f"field {item['field']!r} is not in the data source; valid: {', '.join(binding['fields'])}")
		elif kind not in _KINDS:
			errors.append(f"field kind {kind!r} must be one of: {', '.join(_KINDS)}")
		elif kind == "date" and item["field"] not in {"creation", "modified"} and getattr(meta.get(item["field"]), "fieldtype", None) not in _DATE_FIELDTYPES:
			errors.append(f"field {item['field']!r} is not a Date or Datetime field")
		out.append({"field": item["field"], "label": _label(item["label"], 40), "kind": kind})
	if len({fact["field"] for fact in out}) != len(out):
		errors.append("record fields must not repeat")
	return out


def _related(raw: Any, parent: dict, ctx) -> dict[str, Any]:
	item = spec_object(raw, RELATED)
	table = data_table.validate(_table(item), ctx)
	binding = ctx.binding_rows[table["binding"]]
	links = [name for name, df in ctx.field_map(binding["doctype"]).items() if getattr(df, "fieldtype", None) == "Link" and getattr(df, "options", None) == parent["doctype"]]
	if item["link_field"] not in links:
		raise ContractError(f"link_field {item['link_field']!r} is not a Link from {binding['doctype']} to {parent['doctype']}; valid: {', '.join(links) or 'none'}")
	if item["link_field"] in binding_filter_fields(binding):
		raise ContractError("the related data source already filters its link_field")
	return {**{key: value for key, value in table.items() if key != "kind"}, "link_field": item["link_field"]}


def compile(block: dict, ctx) -> list[dict]:
	index, here = ctx.index, param_js(ctx.page["route"])
	binding = ctx.bindings[block["binding"]]
	name = binding["id"]
	bind_filter(ctx, binding, "name", "=", here)
	titles = ctx.titles.get(name, {})
	settled = f"!{name}.list.loading && ({name}.list.fetched || {name}.list.error)"
	found = f"({name}.data || []).length > 0"
	tables = []
	for n, item in enumerate(block.get("related", []), start=1):
		bind_filter(ctx, ctx.bindings[item["binding"]], item["link_field"], "=", here)
		ctx.index = f"{index}r{n}"  # unique component IDs inside nested blocks
		tables += data_table.compile(_table(item), ctx)
	ctx.index = index
	legacy = None if ctx.navigation_style else ctx.legacy_navigation()
	return [
		*([legacy] if legacy else []),
		*([_back(block["back"], index)] if "back" in block else []),
		_message(f"record-{index}-loading", "Loading", "", f"{{{{ !({settled}) }}}}"),
		_message(f"record-{index}-missing", f"{block['title']} not found", "It may have been removed, or you may not have access to it.", f"{{{{ {settled} && !({found}) }}}}"),
		{
			"componentId": f"record-{index}",
			"componentName": "div",
			"visibilityCondition": f"{{{{ {settled} && {found} }}}}",
			"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "32px", "width": "100%"},
			"mobileStyles": {"gap": "24px"},
			"children": [_head(block, name, titles, index), _facts_grid(block["fields"], name, titles, index), *tables],
		},
	]


def _value(name: str, field: str, titles: dict) -> str:
	record = f"{name}.data[0]"
	return f"({record}.{titles[field][0]} || {record}.{field})" if field in titles else f"{record}.{field}"


def _head(block: dict, name: str, titles: dict, index: int) -> dict:
	return {
		"componentId": "page-header",
		"componentName": "div",
		"originalElement": "header",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "4px", "minWidth": "0px"},
		"children": [
			_text(f"record-{index}-kind", block["title"], "p", "text-sm", {"color": "var(--ink-gray-7)"}),
			_text(
				f"record-{index}-title",
				f"{{{{ String({_value(name, block['title_field'], titles)} || {name}.data[0].name) }}}}",
				"h1",
				"text-2xl",
				{"fontWeight": "600", "color": "var(--ink-gray-9)", "overflowWrap": "anywhere"},
			),
		],
	}


def _facts_grid(facts: list[dict], name: str, titles: dict, index: int) -> dict:
	cells = []
	for position, fact in enumerate(facts, start=1):
		cell_id, value = f"record-{index}-fact-{position}", _value(name, fact["field"], titles)
		empty = f"({value} == null || {value} === '')"
		if fact["kind"] == "badge":
			shown = [{
				"componentId": f"{cell_id}-badge",
				"componentName": "Badge",
				"visibilityCondition": f"{{{{ !{empty} }}}}",
				"componentProps": {"label": f"{{{{ String({value}) }}}}", "theme": "gray", "variant": "subtle", "size": "md"},
				"baseStyles": {"fontSize": "13px", "fontWeight": "600", "minHeight": "24px", "alignSelf": "flex-start"},
			}, {**_fact_text(f"{cell_id}-value", "Not set"), "visibilityCondition": f"{{{{ {empty} }}}}"}]
		else:
			text = date_or_text(value) if fact["kind"] == "date" else f"String({value})"
			shown = [_fact_text(f"{cell_id}-value", f"{{{{ {empty} ? 'Not set' : {text} }}}}")]
		cells.append(
			{
				"componentId": cell_id,
				"componentName": "div",
				"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "4px", "minWidth": "0px", "padding": "12px 0px", **_HAIRLINE},
				"children": [_text(f"{cell_id}-label", fact["label"], "p", "text-sm", {"color": "var(--ink-gray-7)"}), *shown],
			}
		)
	return {
		"componentId": f"record-{index}-facts",
		"componentName": "div",
		"baseStyles": {"display": "grid", "gridTemplateColumns": "repeat(auto-fill, minmax(min(100%, 260px), 1fr))", "columnGap": "32px", "width": "100%"},
		"children": cells,
	}


def _fact_text(block_id: str, text: str) -> dict:
	return _text(block_id, text, "p", "text-base", {"color": "var(--ink-gray-8)", "overflowWrap": "anywhere", "lineHeight": "1.5"})


def _back(back: dict, index: int) -> dict:
	return {
		"componentId": f"record-{index}-back",
		"componentName": "Button",
		"componentProps": {"label": back["label"], "route": back["route"], "variant": "ghost", "iconLeft": "lucide-arrow-left"},
		"baseStyles": {"alignSelf": "flex-start", "minHeight": "32px", "fontSize": "14px", "marginLeft": "-8px"},
		"mobileStyles": {"minHeight": "44px"},
	}


def _message(block_id: str, title: str, caption: str, when: str) -> dict:
	return {
		"componentId": block_id,
		"componentName": "div",
		"attributes": {"role": "status"},
		"visibilityCondition": when,
		"baseStyles": {"display": "flex", "flexDirection": "column", "alignItems": "center", "textAlign": "center", "gap": "8px", "padding": "64px 0px"},
		"children": [
			_text(f"{block_id}-title", title, "h1" if caption else "p", "text-lg" if caption else "text-base", {"color": "var(--ink-gray-8)" if caption else "var(--ink-gray-7)", **({"fontWeight": "600"} if caption else {})}),
			*([_text(f"{block_id}-caption", caption, "p", "text-p-base", {"color": "var(--ink-gray-7)"})] if caption else []),
		],
	}
