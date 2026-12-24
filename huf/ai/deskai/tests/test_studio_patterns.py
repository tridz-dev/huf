"""Layout pattern tests: expansion, slot validation and domain neutrality."""

# ruff: noqa: S101

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import patterns
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, top_level


def _fields(extra=()):
	return ["title", "status", "when", "owner_name", *extra]


def _ctx(doctype, fields):
	rows = {}
	for bid in ("items", "all_items"):
		rows[bid] = {"id": bid, "kind": "document_list", "doctype": doctype, "fields": fields, "filters": [], "sort": {"field": fields[0], "order": "ASC"}, "limit": 20}
	meta = {
		"status": SimpleNamespace(fieldname="status", fieldtype="Select", options="Open\nDone"),
		"title": SimpleNamespace(fieldname="title", fieldtype="Data", options=""),
		"when": SimpleNamespace(fieldname="when", fieldtype="Date", options=""),
		"owner_name": SimpleNamespace(fieldname="owner_name", fieldtype="Data", options=""),
		"parent_thing": SimpleNamespace(fieldname="parent_thing", fieldtype="Link", options=doctype),
	}
	return SimpleNamespace(binding_ids=set(rows), binding_rows=rows, action_ids={"create_x", "close_x"}, action_rows={
		"create_x": {"id": "create_x", "doctype": doctype}, "close_x": {"id": "close_x", "doctype": doctype}}, routes={"/", "/more"}, record_routes={"/things/:thing": doctype}, field_map=lambda dt: meta)


COLS = [{"field": "title", "label": "Title"}, {"field": "status", "label": "Status", "kind": "badge"}]
SLOTS = {
	"work_queue": {"title": "Queue", "binding": "items", "columns": COLS, "primary_action": "create_x", "stats": [{"label": "Open", "binding": "items"}], "empty_title": "Nothing open"},
	"browse_detail": {"title": "Browse", "binding": "items", "search_field": "title", "columns": COLS, "detail_fields": [{"field": "when", "label": "When", "kind": "date"}]},
	"overview": {"title": "Overview", "stats": [{"label": "All", "binding": "all_items"}], "chart": {"binding": "items", "chart_kind": "bar", "group_by": "status"}, "top": {"binding": "items", "columns": COLS}},
	"board": {"title": "Board", "binding": "items", "status_field": "status", "title_field": "title", "meta_fields": ["owner_name"], "filter_field": "status"},
	"schedule": {"title": "Agenda", "binding": "items", "date_field": "when", "title_field": "title"},
	"record": {"title": "Thing", "binding": "items", "title_field": "title", "detail_fields": [{"field": "when", "label": "When", "kind": "date"}], "back": {"route": "/", "label": "Things"}, "related": [{"binding": "all_items", "link_field": "parent_thing", "title": "Parts", "columns": COLS, "empty_title": "No parts", "opens": "/things/:thing", "load_more": True}]},
	"entry": {"title": "Add", "primary_action": "create_x", "binding": "items", "columns": COLS},
}


def _expand_and_validate(name, slots, ctx):
	raw = patterns.expand_pattern({"name": name, "slots": slots}, ctx)
	return raw, [top_level(b["kind"]).validate(b, ctx) for b in raw]


def test_registry_complete():
	assert set(patterns.REGISTRY) == set(SLOTS)


@pytest.mark.parametrize("name", sorted(SLOTS))
def test_each_pattern_expands_to_valid_blocks(name):
	raw, blocks = _expand_and_validate(name, SLOTS[name], _ctx("Thing", _fields()))
	assert blocks[0]["kind"] == ("record" if name == "record" else "page_header")
	assert all(b["kind"] in REGISTRY for b in blocks)
	for module in REGISTRY.values():
		if hasattr(module, "check_page"):
			module.check_page(blocks)


@pytest.mark.parametrize("name", sorted(SLOTS))
def test_domain_neutral_across_doctypes(name):
	_, a = _expand_and_validate(name, SLOTS[name], _ctx("Alpha Record", _fields()))
	_, b = _expand_and_validate(name, SLOTS[name], _ctx("Beta Thing", _fields(["extra"])))
	assert a == b


def test_pattern_sources_name_no_doctype_or_domain():
	text = " ".join(p.read_text() for p in Path(patterns.__file__).parent.glob("*.py")).lower()
	for word in ("book", "loan", "borrower", "librar", "doctype"):
		assert not re.search(rf"\b{word}", text.replace("a data source", "")), word


@pytest.mark.parametrize("name, patch, message", [
	("work_queue", {"binding": "nope"}, "data source"),
	("work_queue", {"columns": [{"field": "ghost", "label": "G"}]}, "field of data source"),
	("work_queue", {"primary_action": "ghost"}, "action ID"),
	("work_queue", {"extra": 1}, "Pattern slots"),
	("work_queue", {"primary_action": {"route": "/nowhere", "label": "Go"}}, "route"),
	("browse_detail", {"search_field": "ghost"}, "search_field"),
	("board", {"status_field": "ghost"}, "status_field"),
	("schedule", {"date_field": 3}, "date_field"),
	("entry", {"title": "<b>x</b>"}, "title"),
])
def test_slot_errors(name, patch, message):
	with pytest.raises(ContractError, match=message):
		patterns.expand_pattern({"name": name, "slots": {**SLOTS[name], **patch}}, _ctx("Thing", _fields()))


def test_missing_required_slot_and_unknown_pattern():
	slots = dict(SLOTS["entry"])
	del slots["primary_action"]
	with pytest.raises(ContractError, match="Pattern slots"):
		patterns.expand_pattern({"name": "entry", "slots": slots}, _ctx("Thing", _fields()))
	with pytest.raises(ContractError, match="Unknown page pattern"):
		patterns.expand_pattern({"name": "mystery", "slots": {}}, _ctx("Thing", _fields()))
	with pytest.raises(ContractError, match="name and slots"):
		patterns.expand_pattern({"name": "entry"}, _ctx("Thing", _fields()))


def test_page_pattern_expands_inside_plan(monkeypatch):
	from huf.ai.deskai.tests import test_studio_plan_v2 as base
	from huf.ai.deskai.studio_authoring import validator
	from huf.ai.deskai.studio_authoring.plan import validate_plan

	monkeypatch.setattr(validator, "frappe", base._frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(base.FIELDS[doctype]))
	plan = base._plan()
	slots = {"title": "Open loans", "binding": "open_loans", "columns": [{"field": "book", "label": "Book"}], "primary_action": "issue_book"}
	plan["pages"][0].pop("layout")
	plan["pages"][0]["pattern"] = {"name": "work_queue", "slots": slots}
	result = validate_plan(plan)
	assert [b["kind"] for b in result["pages"][0]["layout"]] == ["page_header", "data_table"]
	assert "pattern" not in result["pages"][0]
	plan["pages"][0]["layout"] = []
	with pytest.raises(ContractError, match="exactly one"):
		validate_plan(plan)


def test_overview_open_filter_replaces_top_binding_and_sorts_undated_last():
	cols = [*COLS, {"field": "when", "label": "Due", "kind": "date"}]
	ctx = _ctx("Thing", _fields())
	slots = {**SLOTS["overview"], "top": {"binding": "all_items", "open_filter": "items", "columns": cols}}
	blocks = patterns.expand_page({"id": "o", "pattern": {"name": "overview", "slots": slots}}, ctx) if hasattr(patterns, "expand_page") else patterns.REGISTRY["overview"].expand(slots, ctx)
	table = blocks[-1]
	assert table["binding"] == "items"
	assert table["nulls_last"] == "when"
