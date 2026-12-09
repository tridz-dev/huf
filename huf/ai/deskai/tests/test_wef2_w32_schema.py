"""W32: published JSON Schemas, aggregated actionable errors, lenient normalization."""

# ruff: noqa: S101

import copy
import json
from types import SimpleNamespace

import pytest

from huf.ai.deskai.app_builder import schema as bp_schema
from huf.ai.deskai.app_builder import validation
from huf.ai.deskai.contracts import ContractError, SchemaError, user_message
from huf.ai.deskai.studio_authoring import schema as plan_schema
from huf.ai.deskai.studio_authoring import validator
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, top_level
from huf.ai.deskai.studio_authoring.patterns import REGISTRY as PATTERNS
from huf.ai.deskai.studio_authoring.patterns._slots import SLOT_SCHEMA
from huf.ai.deskai.tools import declarations, propose_tools

FIELDS = {"Loan": ["book", "due_date", "status"]}
# Keywords Gemini function calling (via litellm) rejects or silently drops; none may appear in a published schema.
FORBIDDEN = {"oneOf", "$ref", "$defs", "const", "patternProperties", "allOf", "not", "if", "then", "else"}


def _keys(node, found=None):
	found = set() if found is None else found
	if isinstance(node, dict):
		for key, value in node.items():
			found.add(key)
			if key != "properties":
				_keys(value, found)
			else:
				for sub in value.values():
					_keys(sub, found)
	elif isinstance(node, list):
		for item in node:
			_keys(item, found)
	return found


def _plan():
	return {
		"version": 2,
		"app": {"title": "Library", "slug": "library", "show_on_desktop": True},
		"pages": [{"id": "loans", "title": "Loans", "route": "/", "guest_access": False, "layout": [{"kind": "heading", "text": "Loans"}]}],
		"bindings": [{"id": "open_loans", "kind": "document_list", "doctype": "Loan", "fields": ["book"], "filters": [], "sort": {"field": "due_date", "order": "ASC"}, "limit": 20}],
		"actions": [],
	}


# ---- schema is generated from the registries ------------------------------------------------
def test_plan_schema_lists_every_registered_block_and_pattern():
	schema = plan_schema.published_plan_schema()
	layout = schema["properties"]["pages"]["items"]["properties"]["layout"]["items"]
	assert set(layout["properties"]["kind"]["enum"]) == {k for k in REGISTRY if top_level(k)}
	pattern = schema["properties"]["pages"]["items"]["properties"]["pattern"]
	assert set(pattern["properties"]["name"]["enum"]) == set(PATTERNS)
	action_kinds = schema["properties"]["actions"]["items"]["properties"]["kind"]["enum"]
	assert {"create_doc", "set_field", "transition", "issue_book", "return_book"} == set(action_kinds)


def test_new_block_changes_schema_without_editing_it(monkeypatch):
	fake = SimpleNamespace(KIND="gauge", SPEC={"type": "object", "properties": {"kind": {"type": "string", "enum": ["gauge"]}, "needle": {"type": "string"}}, "required": ["kind", "needle"]})
	monkeypatch.setitem(REGISTRY, "gauge", fake)
	layout = plan_schema.published_plan_schema()["properties"]["pages"]["items"]["properties"]["layout"]["items"]
	assert "gauge" in layout["properties"]["kind"]["enum"] and "needle" in layout["properties"]
	assert "gauge: needs needle" in layout["description"]


@pytest.mark.parametrize("kind", sorted(k for k in REGISTRY))
def test_block_spec_is_what_the_validator_enforces(kind):
	"""Top-level keys the validator accepts are exactly SPEC's keys (the validator reads SPEC itself)."""
	module = REGISTRY[kind]
	spec = module.SPEC
	required = set(spec.get("required", []))
	body = {key: "x" for key in required}
	raw = body if kind == "empty_state" else {**body, "kind": kind}
	with pytest.raises(ContractError, match="Expected exactly these fields"):
		module.validate({**raw, "zzz_unknown": 1}, SimpleNamespace(binding_ids=set(), binding_rows={}))


def test_every_pattern_slot_has_a_schema():
	for module in PATTERNS.values():
		assert (module.REQUIRED | module.OPTIONAL) <= set(SLOT_SCHEMA)
	assert plan_schema.published_plan_schema()


def test_published_schemas_are_provider_safe_and_attached_to_the_tools():
	for fn, schema in (
		(propose_tools.deskai_propose_studio_app_draft, plan_schema.published_plan_schema()),
		(propose_tools.deskai_propose_app_blueprint, bp_schema.published_blueprint_schema()),
	):
		declared = fn.tool_params_schema
		assert declared["required"] == ["blueprint"] and declared["properties"]["blueprint"] == schema
		keys = _keys(declared)
		assert not keys & FORBIDDEN and not any(k.startswith("x-") for k in keys)
		json.dumps(declared)
	assert {t["tool_name"] for t in declarations.DESKAI_TOOLS} >= {"deskai_propose_app_blueprint"}


def test_published_schema_survives_gemini_conversion():
	from litellm.llms.vertex_ai.common_utils import _build_vertex_schema

	for schema in (plan_schema.published_plan_schema(), bp_schema.published_blueprint_schema()):
		out = _build_vertex_schema(copy.deepcopy(schema))
		assert out["properties"] and out["type"].lower() == "object"


def test_blueprint_schema_comes_from_validation_constants():
	schema = bp_schema.published_blueprint_schema()
	field = schema["properties"]["doctypes"]["items"]["properties"]["fields"]["items"]["properties"]
	assert set(field["fieldtype"]["enum"]) == validation.FIELD_TYPES
	home = schema["properties"]["home"]["properties"]
	assert set(home["actions"]["items"]["properties"]["group"]["enum"]) == validation.HOME_GROUPS
	assert home["actions"]["maxItems"] == validation.MAX_HOME_ACTIONS


# ---- actionable, aggregated errors ---------------------------------------------------------
def test_studio_plan_reports_every_problem_with_path_and_allowed_values():
	plan = _plan()
	plan["app"]["nav"] = "x"
	plan["pages"][0]["layout"] = [{"type": "heading", "text": "x"}, {"kind": "gauge"}, {"kind": "data_table", "binding": "b", "columns": [{"name": "f", "label": "L"}]}]
	plan["bindings"][0]["sort"] = {"field": "x", "order": "up"}
	with pytest.raises(SchemaError) as caught:
		plan_schema.check_plan(plan_schema.normalize_plan(plan))
	text = str(caught.value)
	assert len(caught.value.errors) >= 6
	assert "app: unknown key 'nav'; did you mean 'navigation'?" in text
	assert "pages[0].layout[0]: unknown key 'type'; did you mean 'kind'?" in text
	assert "pages[0].layout[1].kind: got 'gauge'; allowed: heading" in text
	assert "pages[0].layout[2].columns[0]: unknown key 'name'; allowed: field, label, kind, route" in text
	assert "bindings[0].sort.order: got 'up'; allowed: ASC, DESC" in text
	assert user_message(caught.value) == text  # the model-facing text is never reworded


def test_type_is_rejected_not_silently_renamed():
	plan = _plan()
	plan["pages"][0]["layout"] = [{"type": "heading", "text": "x"}]
	with pytest.raises(SchemaError, match="did you mean 'kind'"):
		plan_schema.check_plan(plan_schema.normalize_plan(plan))


def test_tabs_cannot_nest_page_header_and_errors_carry_the_path():
	plan = _plan()
	plan["pages"][0]["layout"] = [{"kind": "tabs", "tabs": [{"label": "a", "blocks": [{"kind": "page_header", "title": "x"}]}]}]
	with pytest.raises(SchemaError, match=r"layout\[0\]\.tabs\[0\]\.blocks\[0\]\.kind: 'page_header' cannot be nested"):
		plan_schema.check_plan(plan)


def test_page_needs_exactly_one_of_layout_or_pattern():
	plan = _plan()
	del plan["pages"][0]["layout"]
	with pytest.raises(SchemaError, match=r"pages\[0\]: give exactly one of 'layout' or 'pattern'"):
		plan_schema.check_plan(plan)


def test_valid_plan_passes_the_structural_check():
	plan_schema.check_plan(plan_schema.normalize_plan(_plan()))


def test_error_list_is_capped_but_counts_everything():
	errors = [f"p{i}: bad" for i in range(40)]
	text = str(SchemaError(errors))
	assert text.startswith("40 problem(s)") and "...and 16 more" in text


# ---- leniency (harmless spellings only) ----------------------------------------------------
def test_binding_filter_dict_sort_string_and_defaults_normalize_to_what_is_hashed():
	plan = _plan()
	binding = plan["bindings"][0]
	binding["filters"] = {"status": "Issued", "book": ["like", "A%"], "due_date": [">", "2026-01-01"]}
	binding["sort"] = "due_date desc"
	binding["limit"] = "5"
	del plan["pages"][0]["guest_access"]
	out = plan_schema.normalize_plan(plan)
	assert out["bindings"][0]["filters"] == [["status", "=", "Issued"], ["book", "like", "A%"], ["due_date", ">", "2026-01-01"]]
	assert out["bindings"][0]["sort"] == {"field": "due_date", "order": "DESC"}
	assert out["bindings"][0]["limit"] == 5 and out["pages"][0]["guest_access"] is False
	plan_schema.check_plan(out)
	assert plan["bindings"][0]["sort"] == "due_date desc"  # caller's object is not mutated


@pytest.mark.parametrize(("given", "stored"), [("0", 0), ("1", 1), ("true", 1), ("False", 0), (True, 1), (False, 0), (1, 1)])
def test_check_default_normalizes_to_int(given, stored):
	assert bp_schema.normalize_default("Check", given) == stored and type(bp_schema.normalize_default("Check", given)) is int


@pytest.mark.parametrize("given", ["today", "Today", " TODAY "])
def test_date_default_today_normalizes(given):
	assert bp_schema.normalize_default("Date", given) == "Today"


def test_unrecognized_defaults_are_left_for_the_validator_to_reject():
	assert bp_schema.normalize_default("Check", "maybe") == "maybe"
	assert bp_schema.normalize_default("Date", "2026-01-01") == "2026-01-01"


def _spec():
	return {
		"title": "Library Desk",
		"role": "Staff",
		"doctypes": [
			{"name": "Loan", "fields": [
				{"label": "Title", "fieldname": "title", "fieldtype": "Data"},
				{"label": "Returned", "fieldname": "returned", "fieldtype": "Check", "default": "0"},
				{"label": "Issued", "fieldname": "issued_on", "fieldtype": "Date", "default": "today"},
			]},
		],
		"reports": [{"name": "Open", "doctype": "Loan", "columns": ["title"], "filters": {"returned": 0}}],
	}


@pytest.fixture
def boundary(monkeypatch):
	existing = {("Role", "Staff")}
	db = SimpleNamespace(exists=lambda doctype, name=None: (doctype, name) in existing, get_value=lambda doctype, name, field: int(field == "desk_access"))
	monkeypatch.setattr(validation, "frappe", SimpleNamespace(db=db, has_permission=lambda *a, **k: True))


def test_blueprint_lenient_forms_are_normalized_in_the_output(boundary):
	out = validation.validate_blueprint(_spec())
	fields = {f["fieldname"]: f for f in out["doctypes"][0]["fields"]}
	assert fields["returned"]["default"] == 0 and type(fields["returned"]["default"]) is int
	assert fields["issued_on"]["default"] == "Today"
	assert out["reports"][0]["filters"] == [["returned", "=", 0]]
	assert validation.validate_blueprint(_spec()) == out  # deterministic, so the hash is stable


def test_blueprint_reports_all_native_failures_from_the_baseline_run_at_once(boundary):
	spec = _spec()
	spec["doctypes"][0]["fields"][1]["default"] = "maybe"
	spec["doctypes"][0]["fields"][2]["default"] = "2026-01-01"
	spec["reports"][0]["filters"] = [["returned", "equals", 0], ["issued_on", "before_today", "x"]]
	spec["home"] = {"primary": {"label": "Issue", "doctype": "Loan"}, "lists": [{"label": "Late", "doctype": "Loan", "filters": [["issued_on", "before_today", None]]}]}
	with pytest.raises(SchemaError) as caught:
		validation.validate_blueprint(spec)
	text = str(caught.value)
	assert "doctypes[0].fields[1].default: got 'maybe'; a Check default must be 0 or 1" in text or "doctypes[0].fields[1].default" in text
	assert "reports[0].filters[0][1]: got 'equals'; allowed:" in text
	assert "home.primary: missing required key 'open'" in text
	assert "home.lists[0].filters[0][1]: before_today is not allowed in home filters" in text


def test_blueprint_semantic_pass_runs_once_shape_is_valid(boundary):
	spec = _spec()
	spec["doctypes"][0]["fields"][1]["default"] = "maybe"
	spec["doctypes"][0]["fields"][2]["default"] = "2026-01-01"
	spec["reports"][0]["columns"] = ["nope"]
	with pytest.raises(SchemaError) as caught:
		validation.validate_blueprint(spec)
	text = str(caught.value)
	assert "fields[1].default: got 'maybe'; a Check default must be 0 or 1" in text
	assert "fields[2].default: got '2026-01-01'; a Date default must be 'Today'" in text
	assert "reports[0].columns[0]: got 'nope'; allowed fields of Loan: creation, issued_on" in text


# ---- semantic failures are aggregated with paths too ----------------------------------------
def test_unreadable_fields_in_several_bindings_are_reported_together(monkeypatch):
	meta = {"Loan": ["book", "due_date", "status"]}
	frappe_stub = SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name: name in meta),
		has_permission=lambda *a, **k: True,
		get_meta=lambda doctype: SimpleNamespace(istable=0, fields=[SimpleNamespace(fieldname=n, fieldtype="Data") for n in meta[doctype]]),
	)
	monkeypatch.setattr(validator, "frappe", frappe_stub)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(meta[doctype]))
	plan = _plan()
	plan["bindings"] = [
		{**plan["bindings"][0], "id": "a", "fields": ["isbn"]},
		{**plan["bindings"][0], "id": "b", "fields": ["book", "email"]},
	]
	with pytest.raises(SchemaError) as caught:
		validator.validate_typed_plan(plan)
	text = str(caught.value)
	assert "bindings[0]: field 'isbn' is unavailable or not readable on Loan; available: book, due_date, status" in text
	assert "bindings[1]: field 'email' is unavailable" in text


def test_w36_unicode_digits_do_not_crash_normalizers():
	from huf.ai.deskai.app_builder import schema as app_schema
	from huf.ai.deskai.studio_authoring import schema as studio_schema

	assert app_schema.normalize_default("Int", "²") == "²"
	assert app_schema.normalize_default("Int", "٣") == "٣"
	assert app_schema.normalize_default("Int", " -12 ") == -12
	for text, want in (("²", "²"), ("٣", "٣"), ("5", 5)):
		row = {"limit": text}
		studio_schema._normalize_binding(row)
		assert row["limit"] == want
