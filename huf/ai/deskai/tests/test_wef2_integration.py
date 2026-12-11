"""Cross-branch integration: generic bindings x pattern/viz blocks x quality checks x digest names."""

# ruff: noqa: S101

import json
from types import SimpleNamespace

import frappe
import pytest

from huf.ai.deskai.quality import checks
from huf.ai.deskai.studio_authoring import generic_actions, patterns, validator
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan, validate_plan
from huf.ai.deskai.tests import test_studio_generic_actions as base
from huf.ai.deskai.tools import design_context


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
	monkeypatch.setattr(validator, "frappe", base._frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: {f.fieldname for f in base.FIELDS[doctype]})


def _binding(bid, fields):
	return {"id": bid, "kind": "document_list", "doctype": "ToDo", "fields": fields, "filters": [], "sort": {"field": "description", "order": "ASC"}, "limit": 20}


COLS = [{"field": "description", "label": "Task"}, {"field": "status", "label": "Status", "kind": "badge"}]


def _page(pid, route, name, slots):
	return {"id": pid, "title": pid.title(), "route": route, "guest_access": False, "pattern": {"name": name, "slots": slots}}


def _plan():
	return {
		"version": 2,
		"app": {"title": "Tasks", "slug": "tasks", "show_on_desktop": True},
		"pages": [
			_page("queue", "/", "work_queue", {"title": "Queue", "binding": "todos", "columns": COLS, "primary_action": "add_task", "row_action": "close_task", "stats": [{"label": "Open", "binding": "todos"}]}),
			_page("board", "/board", "board", {"title": "Board", "binding": "todos", "status_field": "status", "title_field": "description", "filter_field": "status"}),
			_page("overview", "/overview", "overview", {"title": "Overview", "stats": [{"label": "All", "binding": "todos"}], "chart": {"binding": "todos", "chart_kind": "bar", "group_by": "status"}, "top": {"binding": "todos", "columns": COLS}}),
			_page("agenda", "/agenda", "schedule", {"title": "Agenda", "binding": "dated", "date_field": "date", "title_field": "description"}),
			_page("browse", "/browse", "browse_detail", {"title": "Browse", "binding": "todos", "search_field": "description", "columns": COLS, "detail_fields": [{"field": "date", "label": "Due", "kind": "date"}]}),
		],
		"bindings": [_binding("todos", ["description", "status", "date"]), _binding("dated", ["description", "date"])],
		"actions": [base.ADD, base.CLOSE],
	}


def test_generic_binding_with_patterns_validates_compiles_and_passes_quality(monkeypatch):
	monkeypatch.setattr(frappe, "get_meta", lambda doctype: SimpleNamespace(get_field=lambda n: next(f for f in base.FIELDS[doctype] if f.fieldname == n)), raising=False)
	monkeypatch.setattr(generic_actions, "frappe", frappe)
	plan = validate_plan(_plan())
	pages = compile_typed_plan(plan)
	assert len(pages) == 5
	assert "huf_generic_actions" in json.dumps(pages)
	found = checks.check_studio_plan(plan, field_types={"status": "Select", "date": "Date"})
	assert all(f["severity"] in {"warn", "error"} for f in found)
	assert not [f for f in found if f["check"] == "primary_action" and f["where"] == "/"]


def test_digest_patterns_match_registry():
	assert set(design_context.PATTERNS) == set(patterns.REGISTRY)


@pytest.mark.parametrize("kind", ["Button", "Link"])
def test_quality_checks_tolerate_unknown_nodes(kind):
	tree = [{"componentName": "Box", "children": [{"componentName": kind, "componentProps": None, "children": None}, "junk", {"componentName": "Tabs", "children": [{"componentName": "Chart"}]}]}]
	assert isinstance(checks.check_compiled_page(tree, route="/x"), list)



def test_one_primary_rule_counts_generic_create_triggers():
	solid = {"componentName": "huf_generic_actions", "isStudioComponent": True, "componentProps": {"variant": "solid", "label": "Add record"}}
	header = {"componentName": "div", "originalElement": "header", "children": []}
	one = checks.check_compiled_page([header, solid], route="/a")
	two = checks.check_compiled_page([header, solid, dict(solid)], route="/b")
	assert not [f for f in one if f["check"] == "primary_action"]
	assert [f for f in two if f["check"] == "primary_action"]


def test_work_queue_with_overdue_flag_over_generic_binding_compiles(monkeypatch):
	monkeypatch.setattr(frappe, "get_meta", lambda doctype: SimpleNamespace(get_field=lambda n: next(f for f in base.FIELDS[doctype] if f.fieldname == n)), raising=False)
	monkeypatch.setattr(generic_actions, "frappe", frappe)
	plan = _plan()
	plan["pages"] = [
		{
			"id": "queue", "title": "Queue", "route": "/", "guest_access": False,
			"layout": [
				{"kind": "page_header", "title": "Queue", "primary_action": {"action": "add_task"}},
				{"kind": "data_table", "binding": "todos", "columns": COLS, "row_action": "close_task", "overdue": {"date_field": "date"}},
			],
		}
	]
	pages = compile_typed_plan(validate_plan(plan))
	dump = json.dumps(pages)
	assert "Overdue" in dump and "huf_generic_actions" in dump
