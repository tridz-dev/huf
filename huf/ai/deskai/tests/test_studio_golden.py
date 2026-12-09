"""Golden test: the sample plan's normalized form and compiled output must not drift."""

# ruff: noqa: S101

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from huf.ai.deskai.studio_authoring import layout, validator
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan, validate_plan

GOLDEN = Path(__file__).parent / "golden" / "studio_sample_plan.golden.json"
SAMPLE = Path(__file__).parent / "golden" / "studio_sample_plan.json"

TYPES = {
	"Book": {"title": "Data", "author": "Data", "accession_number": "Data", "active": "Check"},
	"Borrower": {"full_name": "Data", "contact": "Data"},
	"Loan": {"book": "Link", "borrower": "Link", "issued_on": "Date", "due_date": "Date", "returned_on": "Date", "status": "Select"},
}


@pytest.fixture(autouse=True)
def typed_frappe(monkeypatch):
	fake = SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name=None: name in TYPES),
		has_permission=lambda doctype, permission: True,
		get_meta=lambda doctype: SimpleNamespace(fields=[SimpleNamespace(fieldname=n, fieldtype=t) for n, t in TYPES[doctype].items()]),
	)
	monkeypatch.setattr(validator, "frappe", fake)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(TYPES[doctype]))
	monkeypatch.setattr(layout, "_link_titles", lambda b: {"book": ("book_title", "book.title as book_title")} if b["id"] == "open_loans" else {})


def _produce(plan_path):
	plan = json.loads(plan_path.read_text())
	normalized = validate_plan(plan)
	return {"normalized": normalized, "compiled": compile_typed_plan(normalized)}


def test_sample_plan_matches_golden():
	produced = json.loads(json.dumps(_produce(SAMPLE)))
	if os.environ.get("UPDATE_STUDIO_GOLDEN"):
		GOLDEN.write_text(json.dumps(produced, indent=1, sort_keys=False) + "\n")
	assert json.dumps(produced) == json.dumps(json.loads(GOLDEN.read_text()))


def test_layout_adds_recent_rail_list_only_for_marked_navigation_work_queue():
	bindings = {"b": {"id": "b", "doctype": "Loan", "fields": ["book", "status"], "filters": [], "sort": {"field": "due_date", "order": "ASC"}, "limit": 20}}
	main = {"kind": "data_table", "binding": "b", "columns": [{"field": "book"}, {"field": "status"}, {"field": "book"}], "recent_rail": True}
	blocks = [{"kind": "page_header", "title": "Q"}, {"kind": "stat_cards", "cards": []}, main]
	out = layout._with_recent_rail(blocks, bindings)
	assert out[:3] == blocks and out[-1]["binding"] == "b_recent" and len(out[-1]["columns"]) == 2
	assert bindings["b_recent"]["limit"] == 5 and bindings["b_recent"]["sort"] == {"field": "modified", "order": "DESC"}
	assert layout._with_recent_rail([{**main, "recent_rail": False}], bindings) == [{**main, "recent_rail": False}]
