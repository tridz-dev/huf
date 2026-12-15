"""Archetype compiler: golden output per archetype, field resolution and errors. Runs without a bench."""

# ruff: noqa: S101

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError, SchemaError
from huf.ai.deskai.studio_authoring import archetypes, generic_actions, layout, validator
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan, validate_plan

GOLDEN = Path(__file__).parent / "golden" / "studio_archetypes.golden.json"

LOAN = {
	"book": {"label": "Book", "fieldtype": "Link", "options": "Book"},
	"borrower": {"label": "Borrower name", "fieldtype": "Data"},
	"due_date": {"label": "Due date", "fieldtype": "Date"},
	"status": {"label": "Status", "fieldtype": "Select", "options": "Open\nReturned\nLost"},
	"notes": {"label": "Notes", "fieldtype": "Small Text"},
}
TYPES = {"Loan": LOAN}

CASES = {
	"work_queue": {
		"app": "new:Library", "archetype": "work_queue", "title": "Open loans", "doctype": "Loan",
		"fields": ["book", "borrower", "due_date", "status"], "filters": [["status", "=", "Open"]], "group_by": "status",
		"primary_action": {"kind": "set_field", "field": "status", "to": "Returned"},
	},
	"browse_detail": {"app": "new:Library", "archetype": "browse_detail", "title": "Find a loan", "doctype": "Loan", "fields": ["borrower", "book", "due_date", "status"]},
	"overview": {"app": "new:Library", "archetype": "overview", "title": "Loan overview", "doctype": "Loan", "fields": ["book", "borrower", "status"], "group_by": "status"},
	"board": {"app": "new:Library", "archetype": "board", "title": "Loan board", "doctype": "Loan", "fields": ["borrower", "status", "due_date"], "group_by": "status"},
	"schedule": {"app": "new:Library", "archetype": "schedule", "title": "Due dates", "doctype": "Loan", "fields": ["borrower", "due_date", "status"]},
	"entry": {"app": "new:Library", "archetype": "entry", "title": "New loan", "doctype": "Loan", "fields": ["book", "borrower", "due_date"]},
}


def fields_of(doctype):
	return LOAN if doctype == "Loan" else {}


@pytest.fixture(autouse=True)
def typed_frappe(monkeypatch):
	def field(n):
		return SimpleNamespace(fieldname=n, label=LOAN[n]["label"], fieldtype=LOAN[n]["fieldtype"], options=LOAN[n].get("options", ""), read_only=0, reqd=0, default=None)

	fake = SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name=None: name in TYPES),
		has_permission=lambda doctype, permission: True,
		get_meta=lambda doctype: SimpleNamespace(fields=[field(n) for n in LOAN], get_field=field, istable=0, autoname=""),
	)
	monkeypatch.setattr(validator, "frappe", fake)
	monkeypatch.setattr(generic_actions, "frappe", fake)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(TYPES[doctype]))
	monkeypatch.setattr(layout, "_link_titles", lambda b: {})


def _digest(blocks):
	return hashlib.sha256(json.dumps(blocks, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _produce(params):
	plan = validate_plan(archetypes.build_plan(params, fields_of))
	compiled = compile_typed_plan(plan)
	return {"plan": plan, "blocks_sha256": _digest(compiled[0]["blocks"]), "resources": [r["name"] for r in compiled[0]["resources"]]}


@pytest.mark.parametrize("name", sorted(CASES))
def test_each_archetype_validates_and_compiles(name):
	out = _produce(CASES[name])
	page = out["plan"]["pages"][0]
	assert page["layout"][0]["kind"] == "page_header" and page["route"] == "/"
	assert out["plan"]["app"]["slug"] == "library"


def test_golden_per_archetype():
	produced = json.loads(json.dumps({name: _produce(params) for name, params in CASES.items()}))
	if os.environ.get("UPDATE_STUDIO_GOLDEN"):
		GOLDEN.write_text(json.dumps(produced, indent=1) + "\n")
	assert json.dumps(produced) == json.dumps(json.loads(GOLDEN.read_text()))


def test_deterministic_across_runs():
	runs = {json.dumps(_produce(CASES["work_queue"]), sort_keys=True) for _ in range(5)}
	assert len(runs) == 1


def test_aliases_map_to_patterns():
	params = {**CASES["board"], "archetype": "kanban"}
	assert archetypes.build_plan(params, fields_of)["pages"][0]["pattern"]["name"] == "board"
	assert set(archetypes.ALIASES.values()) == set(archetypes.ARCHETYPES)


def test_labels_and_case_resolve_to_fieldnames():
	params = {**CASES["entry"], "fields": ["Book", "BORROWER NAME", "Due date"]}
	plan = archetypes.build_plan(params, fields_of)
	assert plan["bindings"][0]["fields"] == ["book", "borrower", "due_date"]


def test_near_miss_spelling_resolves():
	plan = archetypes.build_plan({**CASES["entry"], "fields": ["borower", "book"]}, fields_of)
	assert plan["bindings"][0]["fields"] == ["borrower", "book"]


def test_unknown_field_error_lists_valid_fields():
	with pytest.raises(SchemaError) as err:
		archetypes.build_plan({**CASES["entry"], "fields": ["book", "zzzz"], "filters": [["nothing", "=", 1]]}, fields_of)
	text = str(err.value)
	assert "unknown field 'zzzz'" in text and "unknown field 'nothing'" in text  # every problem at once
	for name in LOAN:
		assert name in text
	assert "Valid fields" in text


def test_select_value_must_be_an_option():
	with pytest.raises(SchemaError, match="options: Open, Returned, Lost"):
		archetypes.build_plan({**CASES["work_queue"], "filters": [["status", "=", "Gone"]]}, fields_of)
	plan = archetypes.build_plan({**CASES["work_queue"], "filters": [["status", "=", "open"]]}, fields_of)
	assert plan["bindings"][0]["filters"] == [["status", "=", "Open"]]


def test_unknown_parameter_and_archetype_are_listed():
	with pytest.raises(SchemaError) as err:
		archetypes.build_plan({**CASES["entry"], "archetype": "wizard", "bogus": 1}, fields_of)
	assert "bogus" in str(err.value) and "work_queue" in str(err.value)


def test_missing_required_archetype_inputs_name_candidates():
	with pytest.raises(SchemaError, match="candidates: due_date"):
		archetypes.build_plan({**CASES["schedule"], "fields": ["borrower", "status"]}, fields_of)
	with pytest.raises(SchemaError, match="Select fields: status"):
		archetypes.build_plan({**CASES["board"], "group_by": "borrower"}, fields_of)


def test_work_queue_stats_come_from_select_options():
	plan = archetypes.build_plan(CASES["work_queue"], fields_of)
	cards = plan["pages"][0]["pattern"]["slots"]["stats"]
	assert [c["label"] for c in cards] == ["Open", "Returned", "Lost"]
	assert {b["id"] for b in plan["bindings"]} == {"items", "count_open", "count_returned", "count_lost"}


def test_set_field_becomes_row_action_create_becomes_header():
	wq = archetypes.build_plan(CASES["work_queue"], fields_of)
	assert wq["pages"][0]["pattern"]["slots"]["row_action"] == "set_status_returned"
	create = archetypes.build_plan({**CASES["work_queue"], "primary_action": {"kind": "create_doc"}}, fields_of)
	assert create["pages"][0]["pattern"]["slots"]["primary_action"] == "add_loan"


def test_existing_app_keeps_route_and_slug():
	plan = archetypes.build_plan({**CASES["work_queue"], "app": "library-desk", "route": "/open-loans"}, fields_of, app_title="Library")
	assert plan["app"]["slug"] == "library-desk" and plan["app"]["title"] == "Library"
	assert plan["pages"][0]["route"] == "/open-loans" and plan["pages"][0]["id"] == "open_loans"
	with pytest.raises(SchemaError, match="route"):
		archetypes.build_plan({**CASES["work_queue"], "app": "library-desk", "route": "Open Loans"}, fields_of)


def test_not_a_mapping():
	with pytest.raises(ContractError):
		archetypes.build_plan("nope", fields_of)
