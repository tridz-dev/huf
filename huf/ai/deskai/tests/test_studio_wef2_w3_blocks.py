"""Tests for the detail_panel, tabs, search and filter_chips Studio blocks."""

# ruff: noqa: S101

from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, detail_panel, filter_chips, flatten, search, tabs
from huf.ai.deskai.studio_authoring.blocks.context import BlockCompileContext, BlockValidationContext
from huf.ai.deskai.studio_authoring.layout import compile_page

META = {
	"title": SimpleNamespace(fieldtype="Data", options=""),
	"author": SimpleNamespace(fieldtype="Data", options=""),
	"added": SimpleNamespace(fieldtype="Date", options=""),
	"status": SimpleNamespace(fieldtype="Select", options="Available\nOn Loan\nLost"),
	"count": SimpleNamespace(fieldtype="Int", options=""),
}
BINDING = {
	"id": "books",
	"kind": "document_list",
	"doctype": "Book",
	"fields": ["title", "author", "added", "status", "count"],
	"filters": [],
	"sort": {"field": "title", "order": "ASC"},
	"limit": 20,
}


def vctx(binding=BINDING):
	return BlockValidationContext({binding["id"]}, {binding["id"]: binding}, set(), {}, {"/"}, lambda _d: META)


def plan(layout, binding=BINDING):
	page = {"id": "home", "title": "Home", "route": "/", "guest_access": False, "layout": layout}
	return {"app": {"slug": "lib", "title": "Lib"}, "pages": [page], "bindings": [binding], "actions": []}, page


def compiled(layout, binding=BINDING):
	p, page = plan(layout, binding)
	return compile_page(p, page)


def ids(node, out=None):
	out = [] if out is None else out
	out.append(node["componentId"])
	for child in node.get("children", []):
		ids(child, out)
	return out


def find(node, component_id):
	if node["componentId"] == component_id:
		return node
	for child in node.get("children", []):
		hit = find(child, component_id)
		if hit:
			return hit
	return None


def test_registered():
	for kind in ("detail_panel", "tabs", "search", "filter_chips"):
		assert kind in REGISTRY


# detail_panel
def test_detail_panel_validates_and_compiles_responsive_fields():
	block = detail_panel.validate(
		{"kind": "detail_panel", "binding": "books", "title": "Book", "fields": [{"field": "title", "label": "Title"}, {"field": "added", "label": "Added", "kind": "date"}, {"field": "status", "label": "Status", "kind": "badge"}]},
		vctx(),
	)
	blocks, resources = compiled([block])
	assert resources[0]["resource_name"] == "books"
	panel = blocks[0]["children"][0]["children"][-1]
	assert panel["visibilityCondition"].startswith("{{ (books.data || []).length > 0 && ")
	assert panel["tabletStyles"]["position"] == "fixed" and panel["children"][0]["componentName"] == "Button"
	scrim = blocks[0]["children"][0]["children"][-2]
	assert scrim["visibilityCondition"] == "{{ !!selected_books }}" and scrim["baseStyles"]["display"] == "none"
	row = panel["children"][2]
	assert row["tabletStyles"]["gridTemplateColumns"] == "minmax(0, 1fr)"
	assert "selected_books ||" in row["children"][1]["componentProps"]["text"]
	assert panel["children"][4]["children"][1]["componentName"] == "Badge"


@pytest.mark.parametrize(
	"raw",
	[
		{"kind": "detail_panel", "binding": "nope", "fields": [{"field": "title", "label": "T"}]},
		{"kind": "detail_panel", "binding": "books", "fields": []},
		{"kind": "detail_panel", "binding": "books", "fields": [{"field": "secret", "label": "T"}]},
		{"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "T", "kind": "date"}]},
		{"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "T", "kind": "html"}]},
		{"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "<b>"}]},
		{"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "T", "x": 1}]},
		{"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "T"}], "extra": 1},
	],
)
def test_detail_panel_rejects(raw):
	with pytest.raises(ContractError):
		detail_panel.validate(raw, vctx())


def test_table_select_sets_variable_read_by_detail_panel():
	table = REGISTRY["data_table"].validate({"kind": "data_table", "binding": "books", "columns": [{"field": "title", "label": "Title"}], "select": True}, vctx())
	detail = detail_panel.validate({"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "Title"}]}, vctx())
	p, page = plan([table, detail])
	from huf.ai.deskai.studio_authoring.layout import compile_plan

	out = compile_plan(p)[0]
	assert out["variables"] == [{"variable_name": "selected_books", "variable_type": "Object", "initial_value": "null"}]
	row = find(out["blocks"][0], "row-1")
	assert row["componentEvents"]["click"]["script"] == "selected_books.value = dataItem"
	with pytest.raises(ContractError):
		REGISTRY["data_table"].validate({"kind": "data_table", "binding": "books", "columns": [{"field": "title", "label": "T"}], "select": "yes"}, vctx())


# search
def test_search_binds_like_filter_into_resource_and_variable():
	block = search.validate({"kind": "search", "binding": "books", "fields": ["title"], "placeholder": "Find"}, vctx())
	blocks, resources = compiled([block])
	assert resources[0]["filters"] == {"title": ["like", "{{ '%' + (search_books || '') + '%' }}"]}
	control = blocks[0]["children"][0]["children"][-1]["children"][0]
	assert control["componentProps"]["modelValue"] == {"$type": "variable", "name": "search_books"}
	assert control["componentProps"]["placeholder"] == "Find"


@pytest.mark.parametrize(
	"raw",
	[
		{"kind": "search", "binding": "books", "fields": []},
		{"kind": "search", "binding": "books", "fields": ["title", "author"]},
		{"kind": "search", "binding": "books", "fields": ["count"]},
		{"kind": "search", "binding": "books", "fields": ["missing"]},
		{"kind": "search", "binding": "x", "fields": ["title"]},
		{"kind": "search", "binding": "books", "fields": ["title"], "script": "x"},
	],
)
def test_search_rejects(raw):
	with pytest.raises(ContractError):
		search.validate(raw, vctx())


def test_search_rejects_field_already_filtered_and_duplicates():
	filtered = {**BINDING, "filters": [["title", "=", "A"]]}
	with pytest.raises(ContractError):
		search.validate({"kind": "search", "binding": "books", "fields": ["title"]}, vctx(filtered))
	block = search.validate({"kind": "search", "binding": "books", "fields": ["title"]}, vctx())
	with pytest.raises(ContractError):
		search.check_page([block, block])


# filter_chips
def test_filter_chips_options_come_from_meta_and_filter_resource():
	block = filter_chips.validate({"kind": "filter_chips", "binding": "books", "field": "status"}, vctx())
	assert block["options"] == ["Available", "On Loan", "Lost"]
	blocks, resources = compiled([block])
	assert resources[0]["filters"] == {"status": ["=", "{{ chip_books_status || null }}"]}
	strip = blocks[0]["children"][0]["children"][-1]
	assert strip["baseStyles"]["overflowX"] == "auto"
	buttons = strip["children"][0]["componentProps"]
	assert buttons["options"][0] == {"value": "", "label": "All"}
	assert [o["value"] for o in buttons["options"][1:]] == block["options"]


@pytest.mark.parametrize(
	"raw",
	[
		{"kind": "filter_chips", "binding": "books", "field": "title"},
		{"kind": "filter_chips", "binding": "books", "field": "missing"},
		{"kind": "filter_chips", "binding": "nope", "field": "status"},
		{"kind": "filter_chips", "binding": "books", "field": "status", "options": ["x"]},
	],
)
def test_filter_chips_reject(raw):
	with pytest.raises(ContractError):
		filter_chips.validate(raw, vctx())


def test_chips_reject_search_overlap_and_prefiltered_field():
	block = filter_chips.validate({"kind": "filter_chips", "binding": "books", "field": "status"}, vctx())
	other = {"kind": "search", "binding": "books", "fields": ["status"]}
	with pytest.raises(ContractError):
		filter_chips.check_page([block, other])
	with pytest.raises(ContractError):
		filter_chips.validate({"kind": "filter_chips", "binding": "books", "field": "status"}, vctx({**BINDING, "filters": [["status", "=", "Lost"]]}))


# tabs
def _tabs(extra=None):
	return {
		"kind": "tabs",
		"tabs": [
			{"label": "Overview", "blocks": [{"kind": "detail_panel", "binding": "books", "fields": [{"field": "title", "label": "Title"}]}]},
			{"label": "All", "blocks": [{"kind": "search", "binding": "books", "fields": ["title"]}, {"kind": "data_table", "binding": "books", "columns": [{"field": "title", "label": "Title"}]}]},
			*(extra or []),
		],
	}


def test_tabs_validate_recursively_and_compile_unique_panels():
	block = tabs.validate(_tabs(), vctx())
	assert [b["kind"] for b in flatten([block])] == ["tabs", "detail_panel", "search", "data_table"]
	blocks, resources = compiled([block])
	root = blocks[0]["children"][0]["children"][-1]
	strip, first, second = root["children"]
	assert strip["baseStyles"]["overflowX"] == "auto"
	assert [o["value"] for o in strip["children"][0]["componentProps"]["options"]] == ["t1", "t2"]
	assert first["visibilityCondition"] == "{{ tab_1 === 't1' }}"
	assert second["visibilityCondition"] == "{{ tab_1 === 't2' }}"
	all_ids = ids(blocks[0])
	assert len(all_ids) == len(set(all_ids))
	assert resources[0]["filters"]["title"][0] == "like"
	assert second["children"][1]["componentId"].startswith("data-table-1t2b2")


def test_tabs_variables_and_nested_table_names():
	block = tabs.validate(_tabs(), vctx())
	p, page = plan([block])
	from huf.ai.deskai.studio_authoring.layout import compile_plan

	names = [v["variable_name"] for v in compile_plan(p)[0]["variables"]]
	assert names == ["tab_1", "selected_books", "search_books"]


@pytest.mark.parametrize(
	"raw",
	[
		{"kind": "tabs", "tabs": []},
		{"kind": "tabs", "tabs": [{"label": f"T{i}", "blocks": [{"kind": "heading", "text": "x"}]} for i in range(6)]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": []}]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": [{"kind": "tabs", "tabs": []}]}]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": [{"kind": "page_header", "title": "x"}]}]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": [{"kind": "empty_state", "title": "x"}]}]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": [{"kind": "heading", "text": "x"}]}, {"label": "a", "blocks": [{"kind": "heading", "text": "y"}]}]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": [{"kind": "heading"}]}]},
		{"kind": "tabs", "tabs": [{"label": "A", "blocks": [{"kind": "heading", "text": "x"}], "x": 1}]},
	],
)
def test_tabs_reject(raw):
	with pytest.raises(ContractError):
		tabs.validate(raw, vctx())


def test_tabs_accepts_five_and_guest_blocking_follows_children():
	five = {"kind": "tabs", "tabs": [{"label": f"T{i}", "blocks": [{"kind": "heading", "text": "x"}]} for i in range(5)]}
	block = tabs.validate(five, vctx())
	assert not tabs.guest_blocked(block)
	assert tabs.guest_blocked(tabs.validate(_tabs(), vctx()))
	with pytest.raises(ContractError):
		tabs.check_page([block, block])


def test_tabs_count_nested_tables_toward_page_limit():
	table = {"kind": "data_table", "binding": "books", "columns": [{"field": "title", "label": "T"}]}
	block = tabs.validate({"kind": "tabs", "tabs": [{"label": "A", "blocks": [table, table]}]}, vctx())
	outer = [dict(table, columns=block["tabs"][0]["blocks"][0]["columns"])] * 2
	with pytest.raises(ContractError):
		tabs.check_page([*outer, block])
