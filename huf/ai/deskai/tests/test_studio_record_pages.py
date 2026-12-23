"""Record pages, rows that open them, and lists longer than one page. Runs without a bench."""

# ruff: noqa: S101

import json
from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError, SchemaError
from huf.ai.deskai.quality.checks import check_studio_plan
from huf.ai.deskai.studio_authoring import archetypes, existing_app, layout, validator
from huf.ai.deskai.studio_authoring.blocks._routes import is_record_route, suggest_record_route
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan, validate_plan
from huf.ai.external.pages.studio_spec import to_plan

DOCS = {
	"Client": {"client_name": ("Data", ""), "tier": ("Select", "Gold\nSilver"), "joined_on": ("Date", "")},
	"Job": {"subject": ("Data", ""), "client": ("Link", "Client"), "payer": ("Link", "Client"), "status": ("Select", "Open\nDone")},
	"Visit": {"topic": ("Data", ""), "client": ("Link", "Client")},
}
LIST = {
	"archetype": "browse_detail", "route": "/clients", "title": "Clients", "doctype": "Client", "fields": ["client_name", "joined_on"],
	"filter_field": "tier", "limit": 20, "load_more": True, "opens": "/clients/:client",
}  # fmt: skip
RECORD = {
	"archetype": "record", "route": "/clients/:client", "title": "Client", "doctype": "Client", "fields": ["client_name", "tier", "joined_on"],
	"related": [{"doctype": "Visit", "title": "Visits", "fields": ["topic"]}, {"doctype": "Job", "link_field": "client", "title": "Jobs", "fields": ["subject", "status"]}],
}  # fmt: skip


def fields_of(doctype):
	return {n: {"label": n.replace("_", " "), "fieldtype": t, "options": o} for n, (t, o) in DOCS[doctype].items()}


@pytest.fixture(autouse=True)
def site(monkeypatch):
	def meta(doctype):
		rows = [SimpleNamespace(fieldname=n, fieldtype=t, options=o, label=n) for n, (t, o) in DOCS[doctype].items()]
		return SimpleNamespace(fields=rows, istable=0)

	fake = SimpleNamespace(db=SimpleNamespace(exists=lambda _d, name=None: name in DOCS), has_permission=lambda *_a, **_k: True, get_meta=meta)
	monkeypatch.setattr(validator, "frappe", fake)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(DOCS[doctype]))
	monkeypatch.setattr(layout, "_link_titles", lambda b: {})


def app(*pages):
	return to_plan({"app": "new:Clients", "pages": [dict(page) for page in pages]}, fields_of)[0]


def compiled(*pages):
	return {page["route"]: page for page in compile_typed_plan(validate_plan(app(*pages)))}


def walk(nodes):
	for node in nodes:
		yield node
		yield from walk(node.get("children") or [])


def by_id(page):
	return {node["componentId"]: node for node in walk(page["blocks"])}


def test_record_reads_the_route_and_filters_related_lists():
	page = compiled(LIST, RECORD)["/clients/:client"]
	lists = {r["resource_name"]: r for r in page["resources"] if r["resource_type"] == "Document List"}
	here = "{{ (route.params.client || '-none-') }}"
	assert lists["items_2"]["filters"] == {"name": ["=", here]} and "name" in lists["items_2"]["fields"]
	assert lists["related_1_2"]["filters"] == lists["related_2_2"]["filters"] == {"client": ["=", here]}
	ids = by_id(page)
	assert {"record-1-loading", "record-1-missing", "record-1-title", "data-table-1r1", "data-table-1r2"} <= set(ids)
	assert ids["record-1-back"]["componentProps"]["route"] == "/"  # the list is the new app's home page
	assert [n for n in ids if n.startswith("shell-link-")] == ["shell-link-home"]  # a record page is not navigation
	assert ids["shell-link-home"]["componentProps"]["variant"] == "subtle"


def test_rows_are_real_links_and_the_total_follows_the_filters():
	page = compiled(LIST, RECORD)["/"]
	ids = by_id(page)
	link = ids["row-open-4"]
	assert link["componentName"] == "a" and "encodeURIComponent(dataItem.name)" in link["attributes"]["href"]
	assert not any(n.startswith("detail-panel") for n in ids)
	total = next(r for r in page["resources"] if r["resource_name"] == "items_total")
	assert '"tier"' in total["params"]["filters"] and '"client_name"' in total["params"]["filters"]
	assert "start: 0, pageLength: items.pageLength + 20" in ids["more-4-button"]["componentEvents"]["click"]["script"]


def test_literal_filter_values_cannot_close_the_expression():
	page = {**LIST, "filters": [["client_name", "!=", "a }} b"]], "search_field": "client_name"}
	page.pop("search_field")
	page["archetype"] = "work_queue"
	total = next(r for r in compiled(page, RECORD)["/"]["resources"] if r["resource_name"] == "items_total")
	assert total["params"]["filters"].count("}}") == 1
	with pytest.raises(ContractError):
		validate_plan(app({**page, "filters": [["client_name", "=", "{{ alert(1) }}"]]}, RECORD))


def test_plan_is_idempotent_and_read_only_pages_are_not_nagged():
	plan = validate_plan(app(LIST, RECORD))
	assert validate_plan(json.loads(json.dumps(plan))) == plan
	assert [f for f in check_studio_plan(plan, field_types={}) if f["check"] in {"primary_action", "empty_state"}] == []


@pytest.mark.parametrize("value, route", [("/clients", "/clients/:client"), ("/clients/{id}", "/clients/:id"), ("/Clients/<client>", "/clients/:client"), (None, "/customers/:customer")])
def test_near_miss_routes(value, route):
	assert suggest_record_route(value) == route and is_record_route(route)


def test_opens_near_miss_and_wrong_doctype():
	with pytest.raises(ContractError, match="did you mean '/clients/:client'"):
		validate_plan(app({**LIST, "opens": "/clients"}, {**RECORD, "back": "/clients"}))
	jobs = {"archetype": "work_queue", "route": "/jobs", "title": "Jobs", "doctype": "Job", "fields": ["subject"], "opens": "/clients/:client"}
	with pytest.raises(ContractError, match="add a record page for Job"):
		validate_plan(app(LIST, RECORD, jobs))
	with pytest.raises(ContractError, match="record pages: none"):
		validate_plan(app(LIST))


def test_every_record_problem_comes_back_at_once():
	bad = {**RECORD, "app": "clients", "route": "/clients", "limit": 5, "primary_action": {"kind": "create_doc"}, "related": [{"doctype": "Job", "title": "Jobs", "fields": ["subjct", "zzz"]}, {"title": "x"}]}
	with pytest.raises(SchemaError) as err:
		archetypes.build_plan(bad, fields_of)
	text = " ".join(err.value.errors)
	for part in ("did you mean '/clients/:client'", "no primary_action", "does not use limit", "back must be", "unknown field 'zzz'", "through: client, payer", "related[1]: missing doctype, fields"):
		assert part in text, part


def test_list_options_are_refused_where_they_do_nothing():
	page = {"app": "x", "archetype": "schedule", "title": "T", "doctype": "Client", "fields": ["client_name"], "date_field": "joined_on", "opens": "/a/:b", "back": "/"}
	with pytest.raises(SchemaError) as err:
		archetypes.build_plan(page, fields_of)
	assert "opens cannot be used with archetype schedule" in str(err.value) and "back is only for archetype record" in str(err.value)


def test_new_pages_can_link_to_pages_the_app_already_has(monkeypatch):
	monkeypatch.setattr(existing_app, "linkable_routes", lambda _app: ({"/clients"}, {"/jobs/:job": "Job"}))
	params = {**RECORD, "app": "clients", "back": "/clients"}
	params["related"] = [{**RECORD["related"][1], "opens": "/jobs/:job"}]
	plan = validate_plan(archetypes.build_plan(params, fields_of), existing_app=True)
	assert plan["pages"][0]["layout"][0]["related"][0]["opens"] == "/jobs/:job"
	monkeypatch.setattr(existing_app, "existing_pages", lambda _app: [{"route": "/clients/:id", "page_title": "Other"}])
	with pytest.raises(ContractError, match="already used"):
		existing_app.check_conflicts("clients", plan)
