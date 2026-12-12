"""Board, schedule and chart block tests."""

# ruff: noqa: S101

from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, board, chart, schedule

FIELDS = {
	"status": SimpleNamespace(fieldname="status", fieldtype="Select", options="Open\nDoing\nDone"),
	"title": SimpleNamespace(fieldname="title", fieldtype="Data", options=""),
	"owner_name": SimpleNamespace(fieldname="owner_name", fieldtype="Data", options=""),
	"due": SimpleNamespace(fieldname="due", fieldtype="Date", options=""),
	"notes": SimpleNamespace(fieldname="notes", fieldtype="Text", options=""),
}
BINDING = {"id": "tasks", "kind": "document_list", "doctype": "Task", "fields": ["title", "status", "due", "owner_name"], "filters": [["status", "!=", "Done"]], "sort": {"field": "due", "order": "ASC"}, "limit": 50}


def _vctx():
	return SimpleNamespace(binding_ids={"tasks"}, binding_rows={"tasks": BINDING}, field_map=lambda dt: FIELDS)


def _cctx(index=1):
	resources = []
	return SimpleNamespace(
		plan={"app": {"slug": "x"}}, page={"id": "home"}, bindings={"tasks": BINDING}, resources=resources, index=index,
		add_list_resource=lambda b: resources.append({"resource_name": b["id"]}),
	)


def _walk(block):
	yield block
	for child in block.get("children", []):
		yield from _walk(child)


def test_registered():
	assert {"board", "schedule", "chart"} <= set(REGISTRY)


def test_board_columns_from_select_options_and_scroll():
	raw = {"kind": "board", "binding": "tasks", "group_by": "status", "title_field": "title", "meta_fields": ["owner_name"], "badge_field": "due"}
	block = board.validate(raw, _vctx())
	assert block["columns"] == ["Open", "Doing", "Done"]
	out = board.compile(block, _cctx())[0]
	assert out["baseStyles"]["overflowX"] == "auto"
	assert len(out["children"]) == 3
	assert any(n["componentName"] == "Badge" for n in _walk(out))


@pytest.mark.parametrize("patch", [
	{"group_by": "title"}, {"group_by": "missing"}, {"title_field": "notes"}, {"meta_fields": ["title"]},
	{"meta_fields": ["a", "b", "c", "d"]}, {"binding": "nope"}, {"script": "x"},
])
def test_board_rejects(patch):
	raw = {"kind": "board", "binding": "tasks", "group_by": "status", "title_field": "title", **patch}
	with pytest.raises(ContractError):
		board.validate(raw, _vctx())


def test_schedule_agenda_flags_overdue():
	block = schedule.validate({"kind": "schedule", "binding": "tasks", "date_field": "due", "title_field": "title"}, _vctx())
	out = schedule.compile(block, _cctx())[0]
	assert "'Today'" in out["componentProps"]["data"] and "'Tomorrow'" in out["componentProps"]["data"]
	badge = next(n for n in _walk(out) if n["componentName"] == "Badge")
	assert badge["componentProps"]["theme"] == "red" and badge["visibilityCondition"]


@pytest.mark.parametrize("patch", [{"date_field": "title"}, {"date_field": "nope"}, {"extra": 1}])
def test_schedule_rejects(patch):
	raw = {"kind": "schedule", "binding": "tasks", "date_field": "due", "title_field": "title", **patch}
	with pytest.raises(ContractError):
		schedule.validate(raw, _vctx())


@pytest.mark.parametrize("kind, component", [("bar", "BarChart"), ("line", "LineChart"), ("donut", "DonutChart")])
def test_chart_uses_native_component_and_get_list(kind, component):
	block = chart.validate({"kind": "chart", "binding": "tasks", "chart_kind": kind, "group_by": "status", "title": "By status"}, _vctx())
	ctx = _cctx()
	out = chart.compile(block, ctx)[0]
	plot = next(n for n in _walk(out) if n["componentName"] == component)
	assert plot["componentProps"]["data"] == "{{ tasks_by_status.data || [] }}"
	res = ctx.resources[0]
	assert res["url"] == "/api/method/frappe.client.get_list"
	assert res["params"]["group_by"] == "status" and res["params"]["filters"] == {"status": ["!=", "Done"]}


@pytest.mark.parametrize("patch", [{"chart_kind": "pie"}, {"aggregate": "sum"}, {"group_by": "notes"}, {"group_by": 3}, {"title": "<b>"}, {"x": 1}])
def test_chart_rejects(patch):
	raw = {"kind": "chart", "binding": "tasks", "chart_kind": "bar", "group_by": "status", **patch}
	with pytest.raises(ContractError):
		chart.validate(raw, _vctx())
