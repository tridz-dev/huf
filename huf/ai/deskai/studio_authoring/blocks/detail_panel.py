"""Detail panel: labelled fields of the selected record (or the first record when none is selected)."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _HAIRLINE, _text
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _list, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain
from huf.ai.deskai.studio_authoring.blocks.data.data_table import _MONTHS

KIND = "detail_panel"
_KINDS = {"text", "date", "badge"}
_DATE_FIELDTYPES = {"Date", "Datetime"}
_MAX_FIELDS = 8
FIELD = obj({"field": FIELD_NAME, "label": string(40), "kind": enum(sorted(_KINDS))}, ["field", "label"])
SPEC = obj({"kind": enum([KIND]), "binding": BINDING_ID, "fields": array(FIELD, 1, _MAX_FIELDS), "title": string(80)}, ["kind", "binding", "fields"], "Detail of the row selected in a table with select:true.")



def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	from huf.ai.deskai.studio_authoring.blocks import flatten

	if sum(b["kind"] == KIND for b in flatten(blocks)) > 2:
		raise ContractError("A page can have at most two detail panels")


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = ctx.binding_rows.get(row["binding"])
	if binding is None:
		raise ContractError("Detail panel references an unknown data source")
	meta = ctx.field_map(binding["doctype"])
	fields = []
	for item in _list(row["fields"], 1, _MAX_FIELDS, "detail fields"):
		item = spec_object(item, FIELD)
		kind = item.get("kind", "text")
		if kind not in _KINDS:
			raise ContractError("Detail field kind must be text, date or badge")
		if item["field"] not in binding["fields"]:
			raise ContractError("Detail fields must be fields of the data source")
		if kind == "date" and getattr(meta.get(item["field"]), "fieldtype", None) not in _DATE_FIELDTYPES:
			raise ContractError("Date fields must use a Date or Datetime field")
		fields.append({"field": item["field"], "label": _label(item["label"], 40), "kind": kind})
	if len({f["field"] for f in fields}) != len(fields):
		raise ContractError("Detail fields must not repeat a field")
	result = {"kind": KIND, "binding": binding["id"], "fields": fields}
	if "title" in row:
		result["title"] = _label(row["title"], 80)
	return result


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	name = binding["id"]
	ctx.add_list_resource(binding)
	ctx.add_variable(f"selected_{name}", "Object", "null")
	index = ctx.index
	record = f"(selected_{name} || ({name}.data || [])[0] || {{}})"
	children = []
	if "title" in block:
		children.append(_text(f"detail-{index}-title", block["title"], "h2", "text-lg", {"fontWeight": "600", "color": "var(--ink-gray-8)"}))
	for position, item in enumerate(block["fields"], start=1):
		cell_id = f"detail-{index}-{position}"
		value = f"{record}.{item['field']}"
		if item["kind"] == "date":
			shown = f"({value} ? (+{value}.slice(8, 10)) + ' ' + {_MONTHS}[+{value}.slice(5, 7) - 1] + ' ' + {value}.slice(0, 4) : '')"
			inner = _text(f"{cell_id}-value", f"{{{{ {shown} }}}}", "p", "text-base", {"color": "var(--ink-gray-8)"})
		elif item["kind"] == "badge":
			inner = {
				"componentId": f"{cell_id}-badge",
				"componentName": "Badge",
				"componentProps": {"label": f"{{{{ {value} }}}}", "theme": "gray", "variant": "subtle", "size": "md"},
			}
		else:
			inner = _text(f"{cell_id}-value", f"{{{{ {value} ?? '' }}}}", "p", "text-base", {"color": "var(--ink-gray-8)"})
		children.append(
			{
				"componentId": cell_id,
				"componentName": "div",
				"baseStyles": {
					"display": "grid",
					"gridTemplateColumns": "minmax(0, 1fr) minmax(0, 2fr)",
					"columnGap": "16px",
					"alignItems": "center",
					"minHeight": "40px",
					**_HAIRLINE,
				},
				"tabletStyles": {"gridTemplateColumns": "minmax(0, 1fr)", "rowGap": "2px", "padding": "8px 0px"},
				"children": [_text(f"{cell_id}-label", item["label"], "p", "text-sm", {"color": "var(--ink-gray-7)"}), inner],
			}
		)
	sheet = f"selected_{name}"
	# Phones (<768px): the panel is a bottom sheet over a scrim, shown only once a row is selected.
	children.insert(
		0,
		{
			"componentId": f"detail-{index}-close",
			"componentName": "Button",
			"componentProps": {"label": "Close", "variant": "ghost", "size": "sm"},
			"baseStyles": {"display": "none", "alignSelf": "flex-end"},
			"tabletStyles": {"display": "flex"},
			"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": f"{sheet}.value = null"}},
		},
	)
	return [
		{
			"componentId": f"detail-{index}-scrim",
			"componentName": "div",
			"visibilityCondition": f"{{{{ !!{sheet} }}}}",
			"baseStyles": {"display": "none"},
			"tabletStyles": {"display": "block", "position": "fixed", "top": "0px", "right": "0px", "bottom": "0px", "left": "0px", "zIndex": "49", "backgroundColor": "rgba(0, 0, 0, 0.4)"},
			"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": f"{sheet}.value = null"}},
		},
		{
			"componentId": f"detail-panel-{index}",
			"componentName": "div",
			"visibilityCondition": f"{{{{ ({name}.data || []).length > 0 && ((typeof window !== 'undefined' && window.innerWidth >= 768) || !!{sheet}) }}}}",
			"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "8px", "width": "100%"},
			"tabletStyles": {
				"position": "fixed", "left": "0px", "right": "0px", "bottom": "0px", "width": "100%", "maxHeight": "70vh", "overflowY": "auto", "zIndex": "50",
				"padding": "16px", "backgroundColor": "var(--surface-base)", "borderRadius": "16px 16px 0px 0px", "boxShadow": "0 -8px 24px rgba(0, 0, 0, 0.18)",
			},
			"children": children,
		},
	]
