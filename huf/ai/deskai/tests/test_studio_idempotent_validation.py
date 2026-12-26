"""validate(normalize(plan)) == normalize(plan) for every registered block and pattern."""

# ruff: noqa: S101

import pytest

from huf.ai.deskai.studio_authoring import patterns
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, top_level
from huf.ai.deskai.tests.test_studio_patterns import COLS, SLOTS, _ctx, _fields

LAYOUT = {
	"heading": {"kind": "heading", "text": "Section"},
	"record_list": {"kind": "record_list", "binding": "items"},
	"page_header": {"kind": "page_header", "title": "Page", "subtitle": "Sub", "primary_action": {"action": "create_x"}},
	"stat_cards": {"kind": "stat_cards", "cards": [{"label": "All", "binding": "items", "tone": "blue"}]},
	"data_table": {"kind": "data_table", "binding": "items", "columns": COLS, "select": True, "overdue": {"date_field": "when"}, "empty": {"title": "None", "caption": "Nothing", "cta": "create_x"}},
	"action_button": {"kind": "action_button", "action": "create_x"},
	"empty_state": {"title": "Empty", "caption": "None yet", "cta": "create_x"},
	"detail_panel": {"kind": "detail_panel", "binding": "items", "title": "Detail", "fields": [{"field": "when", "label": "When", "kind": "date"}]},
	"search": {"kind": "search", "binding": "items", "fields": ["title"], "placeholder": "Find"},
	"filter_chips": {"kind": "filter_chips", "binding": "items", "field": "status"},
	"tabs": {"kind": "tabs", "tabs": [{"label": "One", "blocks": [{"kind": "heading", "text": "In tab"}]}, {"label": "Two", "blocks": [{"kind": "filter_chips", "binding": "all_items", "field": "status"}]}]},
	"board": {"kind": "board", "binding": "items", "group_by": "status", "title_field": "title", "meta_fields": ["owner_name"], "badge_field": "when"},
	"schedule": {"kind": "schedule", "binding": "items", "date_field": "when", "title_field": "title"},
	"record": patterns.expand_pattern({"name": "record", "slots": SLOTS["record"]}, _ctx("Thing", _fields()))[0],
	"chart": {"kind": "chart", "binding": "items", "chart_kind": "bar", "group_by": "status", "title": "By status"},
}


def _twice(raw, ctx):
	module = top_level(raw.get("kind")) or REGISTRY["empty_state"]
	once = module.validate(raw, ctx)
	return once, module.validate(once, ctx)


def test_layout_covers_every_registered_block():
	assert set(LAYOUT) == set(REGISTRY)


@pytest.mark.parametrize("kind", sorted(LAYOUT))
def test_every_block_accepts_its_normalized_output(kind):
	once, twice = _twice(LAYOUT[kind], _ctx("Thing", _fields()))
	assert twice == once


@pytest.mark.parametrize("name", sorted(SLOTS))
def test_every_pattern_output_is_stable_under_revalidation(name):
	ctx = _ctx("Thing", _fields())
	for raw in patterns.expand_pattern({"name": name, "slots": SLOTS[name]}, ctx):
		once, twice = _twice(raw, ctx)
		assert twice == once


def test_work_queue_overdue_and_select_slots():
	ctx = _ctx("Thing", _fields())
	slots = {**SLOTS["work_queue"], "overdue": {"date_field": "when"}, "select": True}
	table = [b for b in patterns.expand_pattern({"name": "work_queue", "slots": slots}, ctx) if b["kind"] == "data_table"][0]
	assert table["overdue"] == {"date_field": "when"} and table["select"] is True


def _plan_frappe(monkeypatch):
	from types import SimpleNamespace

	from huf.ai.deskai.studio_authoring import validator

	meta = {
		"title": SimpleNamespace(fieldname="title", fieldtype="Data", options=""),
		"status": SimpleNamespace(fieldname="status", fieldtype="Select", options="Open\nDone"),
		"when": SimpleNamespace(fieldname="when", fieldtype="Date", options=""),
		"owner_name": SimpleNamespace(fieldname="owner_name", fieldtype="Data", options=""),
		"parent_thing": SimpleNamespace(fieldname="parent_thing", fieldtype="Link", options="Thing"),
	}
	frappe_mock = SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name: name == "Thing"),
		has_permission=lambda doctype, permission: True,
		get_meta=lambda doctype: SimpleNamespace(fields=list(meta.values()), istable=0),
		get_permitted_fields=lambda doctype: list(meta),
	)
	monkeypatch.setattr(validator, "frappe", frappe_mock)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(meta))
	monkeypatch.setattr(validator, "is_denylisted", lambda *a, **k: False)


def test_validate_plan_is_idempotent_for_every_block_and_pattern(monkeypatch):
	_plan_frappe(monkeypatch)
	from huf.ai.deskai.studio_authoring.validator import validate_typed_plan

	def binding(bid):
		return {"id": bid, "kind": "document_list", "doctype": "Thing", "fields": ["title", "status", "when", "owner_name"], "filters": [], "sort": {"field": "title", "order": "ASC"}, "limit": 20}

	kinds = ("page_header", "stat_cards", "search", "filter_chips", "data_table", "detail_panel", "board", "schedule", "chart", "heading", "empty_state")
	layout = [{**LAYOUT[k], "fields": ["title"]} if k == "search" else LAYOUT[k] for k in kinds if k != "empty_state"]
	tabs = {"kind": "tabs", "tabs": [{"label": "One", "blocks": [{"kind": "heading", "text": "In tab"}]}, {"label": "Two", "blocks": [{"kind": "filter_chips", "binding": "all_items", "field": "status"}]}]}
	pages = [
		{"id": f"p_{n}", "title": f"Page {n}", "route": "/" if n == "work_queue" else "/things/:thing" if n == "record" else "/" + n.replace("_", "-"), "guest_access": False, "pattern": {"name": n, "slots": SLOTS[n]}}
		for n in sorted(SLOTS)
	]
	pages.append({"id": "everything", "title": "Everything", "route": "/everything", "guest_access": False, "layout": [layout[0], layout[1], *layout[2:3], tabs, *layout[4:]]})
	plan = {
		"version": 2,
		"app": {"title": "Things", "slug": "things", "show_on_desktop": False},
		"pages": pages,
		"bindings": [binding("items"), binding("all_items")],
		"actions": [{"id": "create_x", "kind": "create_doc", "doctype": "Thing", "label": "Add", "fields": ["title"]}],
	}
	once = validate_typed_plan(plan)
	assert validate_typed_plan(once) == once
