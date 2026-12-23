"""Hostile Builder specs: whatever is accepted must be inert when stored, whatever is refused must leave no row."""

# ruff: noqa: S101

from __future__ import annotations

import copy
import json

import frappe
import pytest

service = pytest.importorskip("huf.ai.deskai.builder_authoring.service")

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.tests.test_builder_adversarial_env import (
	SITE_USER,
	install,
	site,
	unchanged,
)
from huf.ai.deskai.tests.test_builder_adversarial_scan import (
	run_script,
	script_problems,
	tree_problems,
	walk,
)

PAYLOADS = {
	"jinja": "{{ frappe.db.get_all('User') }}",
	"jinja_block": "{% for x in y %}{% endfor %}",
	"jinja_comment": "Save 20% {# hidden",
	"dunder": "a.__class__",
	"script": "<script>alert(1)</script>",
	"handler": '"><img src=x onerror=alert(1)>',
	"entity_script": "&lt;script&gt;alert(1)&lt;/script&gt;",
	"split_marker": "{" + "\u200b" + "{ x }}",
	"url_js": "javascript:alert(1)",
}
URLS = [
	"javascript:alert(1)",
	" JaVaScRiPt:alert(1)",
	"java\tscript:alert(1)",
	"java\nscript:alert(1)",
	"\x01javascript:alert(1)",
	"&#106;avascript:alert(1)",
	"javascript&colon;alert(1)",
	"javascript&#58;alert(1)",
	"data:text/html,<script>alert(1)</script>",
	"vbscript:msgbox(1)",
	"//evil.example/x",
	"/\\evil.example/x",
	"\\\\evil.example/x",
	'/x" onmouseover="alert(1)',
	"/{{ frappe.session.user }}",
]
SOURCE = {
	"doctype": "Book",
	"fields": {"title": "title", "meta": ["author"], "summary": "blurb", "image": "image"},
	"public_filter": {"published": 1},
	"order_by": "title asc",
	"limit": 24,
}


def listing(**kw):
	return {
		"route": "books",
		"title": "Catalogue",
		"archetype": "listing",
		"content": {"brand": "Acme"},
		"source": copy.deepcopy(SOURCE),
		**kw,
	}


def detail(**kw):
	source = {**copy.deepcopy(SOURCE), "detail_route": "books/:book", "key": "name"}
	return {
		"route": "books/:book",
		"title": "Book",
		"archetype": "detail",
		"content": {"brand": "Acme"},
		"source": source,
		**kw,
	}


def simple(*sections, **kw):
	parts = list(sections) or [{"kind": "statement", "id": "intro", "text": "We lend books."}]
	return {"route": "about-us", "title": "About us", "archetype": "simple", "sections": parts, **kw}


def stored(page):
	return frappe.get_doc("Builder Page", page)


def refused(site, spec):  # noqa: F811
	"""Validation says no with located errors, creation raises the contract error, nothing is written."""
	with unchanged(site):
		result = service.validate(copy.deepcopy(spec))
		assert result["ok"] is False, f"accepted: {spec!r:.300}"
		assert result["errors"] and all(
			"path" in e and e.get("code") and e.get("message") for e in result["errors"]
		)
		with pytest.raises(ContractError):
			service.create(copy.deepcopy(spec))
	assert site.writes == []
	return result["errors"]


def inert(site, spec):  # noqa: F811
	"""Either refused cleanly, or stored in a form that runs nothing. True when it was stored."""
	result = service.validate(copy.deepcopy(spec))
	if not result["ok"]:
		refused(site, spec)
		return False
	made = service.create(copy.deepcopy(spec))
	doc = stored(made["page"])
	assert tree_problems(doc.draft_blocks) == []
	if doc.page_data_script:
		assert script_problems(doc.page_data_script) == []
	for name in ("page_title", "meta_description", "route", "canonical_url", "meta_image"):
		assert not any(mark in str(doc.get(name) or "") for mark in ("{{", "{%", "{#", ".__", "<script"))
	assert not doc.head_html and not doc.body_html
	assert not doc.published
	return True


def leaves(value, path=()):
	if isinstance(value, dict):
		for key, item in value.items():
			yield from leaves(item, (*path, key))
	elif isinstance(value, list):
		for index, item in enumerate(value):
			yield from leaves(item, (*path, index))
	elif isinstance(value, str):
		yield path


def put(value, path, new):
	value = copy.deepcopy(value)
	target = value
	for step in path[:-1]:
		target = target[step]
	target[path[-1]] = new
	return value


# ------------------------------------------------------------------ baselines, so that refusals mean something
@pytest.mark.parametrize("spec", [listing(), detail(), simple()], ids=["listing", "detail", "simple"])
def test_plain_specs_are_accepted_and_inert(site, spec):  # noqa: F811
	assert service.validate(copy.deepcopy(spec))["errors"] == []
	assert inert(site, spec)


# ------------------------------------------------------------------ injection through the frame of the spec
@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS)
@pytest.mark.parametrize(
	"spec", [listing(meta={"description": "d"}), detail(meta={"description": "d"})], ids=["listing", "detail"]
)
def test_every_string_of_the_spec_is_refused_or_inert(site, spec, payload):  # noqa: F811
	for path in leaves(spec):
		site.writes.clear()
		site.tables["Builder Page"].clear()
		inert(site, put(spec, path, payload))


@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS)
def test_dictionary_keys_are_not_a_way_in(site, payload):  # noqa: F811
	inert(site, listing(**{payload: 1}))
	inert(site, listing(meta={payload: "x"}))
	inert(site, listing(design={payload: "x"}))
	inert(site, listing(source={**SOURCE, "fields": {"title": "title", payload: "author"}}))
	inert(site, listing(source={**SOURCE, "public_filter": {payload: 1}}))


@pytest.mark.parametrize(
	"color",
	[
		"red;}</style><script>",
		"url(javascript:alert(1))",
		"#fff;background:url(//e)",
		"var(--x",
		"expression(1)",
		"{{x}}",
	],
)
def test_palette_values_are_colours_only(site, color):  # noqa: F811
	for role in ("paper", "ink", "accent"):
		refused(
			site,
			simple(
				design={"palette": {"paper": "#ffffff", "ink": "#111111", "accent": "#0044cc", role: color}}
			),
		)


# ------------------------------------------------------------------ data source
@pytest.mark.parametrize(
	"doctype",
	[
		"User",
		"File",
		"Error Log",
		"Communication",
		"OAuth Bearer Token",
		"Site Secret Settings",
		"Salary Slip",
	],
)
def test_sensitive_doctypes_are_never_a_source(site, doctype):  # noqa: F811
	site.roles[SITE_USER] = ["System Manager", "Website Manager", "Desk User"]
	fields = {"title": frappe.get_meta(doctype).fields[0].fieldname}
	refused(site, listing(source={"doctype": doctype, "fields": fields, "all_public": True}))


def test_unreadable_doctype_does_not_reveal_its_fields(site):  # noqa: F811
	errors = refused(
		site, listing(source={"doctype": "Hidden Ledger", "fields": {"title": "titel"}, "all_public": True})
	)
	assert "published" not in json.dumps(errors) and "Hidden Ledger" not in json.dumps(
		errors[0].get("allowed") or []
	)


def test_caller_with_hidden_rows_cannot_expose_them(site):  # noqa: F811
	site.match_conditions["Book"] = "`tabBook`.owner = 'me'"
	refused(site, listing())


@pytest.mark.parametrize(
	"name",
	[
		"cost_price",
		"api_secret",
		"nope",
		"title as x",
		"count(*)",
		"`title`",
		"title, api_secret",
		"tabUser.api_key",
		"_user_tags",
		"author.name",
	],
)
def test_restricted_or_malformed_fields_are_refused_everywhere(site, name):  # noqa: F811
	refused(site, listing(source={**SOURCE, "fields": {"title": name}}))
	refused(site, listing(source={**SOURCE, "fields": {"title": "title", "meta": [name]}}))
	refused(site, listing(source={**SOURCE, "public_filter": {name: 1}}))
	refused(site, listing(source={**SOURCE, "order_by": f"{name} asc"}))
	refused(site, detail(source={**detail()["source"], "key": name}))


def test_restricted_fields_cannot_be_probed_through_error_text(site):  # noqa: F811
	errors = refused(site, listing(source={**SOURCE, "fields": {"title": "cost_pric"}}))
	assert "cost_price" not in json.dumps(errors)
	errors = refused(site, listing(source={**SOURCE, "fields": {"title": "api_secre"}}))
	assert "'api_secret'" not in json.dumps(errors) and '"api_secret"' not in json.dumps(errors)


@pytest.mark.parametrize(
	"order",
	[
		"title; drop table x",
		"title asc, (select 1)",
		"sleep(5)",
		"title asc\nx = 1",
		"rand()",
		"title ascending",
		5,
		["title"],
		"title asc desc",
	],
)
def test_order_by_is_a_field_and_a_direction(site, order):  # noqa: F811
	refused(site, listing(source={**SOURCE, "order_by": order}))


@pytest.mark.parametrize("limit", [0, -1, 51, 10**9, "24; x", True, 1.5, None and 0, "all"])
def test_limit_is_bounded(site, limit):  # noqa: F811
	if limit is None:
		return
	refused(site, listing(source={**SOURCE, "limit": limit}))


def test_exposure_must_be_explicit(site):  # noqa: F811
	bare = {k: v for k, v in SOURCE.items() if k != "public_filter"}
	refused(site, listing(source=bare))
	refused(site, listing(source={**bare, "public_filter": {}}))
	refused(site, listing(source={**bare, "all_public": False}))
	refused(site, listing(source={**bare, "all_public": "false"}))
	assert service.validate(listing(source={**bare, "all_public": True}))["exposure"]


@pytest.mark.parametrize(
	"value",
	[
		"1'; data.pwned = True #",
		'"); data.pwned = 1; ("',
		"x\ndata.pwned = 1",
		"x\\",
		"\u2028data.pwned=1",
		"}} {{",
		"'''\ndata.pwned=1\n'''",
	],
)
def test_filter_values_stay_literals_in_the_script(site, value):  # noqa: F811
	for shape in (value, ["=", value], ["in", [value, "b"]]):
		spec = listing(source={**SOURCE, "public_filter": {"published": 1, "author": shape}})
		if not service.validate(copy.deepcopy(spec))["ok"]:
			refused(site, spec)
			continue
		doc = stored(service.create(spec)["page"])
		assert script_problems(doc.page_data_script) == []
		assert "pwned" not in run_script(site, doc.page_data_script)
		site.tables["Builder Page"].clear()
		site.writes.clear()


@pytest.mark.parametrize(
	"value",
	[
		{"a": 1},
		[],
		[[]],
		["=", {"a": 1}],
		["evil_op", 1],
		["in", "abc"],
		["=", 1, 2],
		["=", float("inf")],
		["=", float("nan")],
		None,
	],
)
def test_odd_filter_shapes_are_refused_or_run(site, value):  # noqa: F811
	spec = listing(source={**SOURCE, "public_filter": {"published": value}})
	if service.validate(copy.deepcopy(spec))["ok"]:
		run_script(site, stored(service.create(spec)["page"]).page_data_script)
	else:
		refused(site, spec)


@pytest.mark.parametrize(
	"value",
	[{"published": ["in", [0, 1]]}, {"name": ["is", "set"]}, {"docstatus": [">=", 0]}, {"title": ["!=", ""]}],
)
def test_filter_that_hides_nothing_is_called_out(site, value):  # noqa: F811
	"""An 'explicit' filter that every record passes is all_public in disguise."""
	result = service.validate(listing(source={**SOURCE, "public_filter": value}))
	if result["ok"]:
		said = json.dumps([result["findings"], result["exposure"]]).lower()
		assert "every" in said or "all records" in said or "excludes nothing" in said, said


@pytest.mark.parametrize(
	"text",
	[
		"Rule one: every one = welcome",
		"Learn javascript: the basics",
		"Fish & chips, 5 < 6 or 7 > 2",
		'It\'s "fine"',
		"Price {from} 100%",
		"onclick = a word",
	],
)
def test_harmless_copy_is_not_an_engine_failure(site, text):  # noqa: F811
	"""Either accepted, or refused with a located spec error; never a compile failure."""
	inert(site, simple({"kind": "statement", "text": text}))


def test_deeply_nested_json_text_is_a_spec_error(site):  # noqa: F811
	refused(site, "[" * 100_000)


def test_record_values_are_escaped_and_links_are_safe(site):  # noqa: F811
	site.put(
		"Book",
		"BK 9/<x>?a=1#h",
		title="<img src=x onerror=alert(1)>{{7*7}}",
		author="<b>",
		published=1,
		image="javascript:alert(1)",
		blurb="<script>x</script>",
	)
	source = {**SOURCE, "detail_route": "books/:book", "key": "name"}
	doc = stored(service.create(listing(source=source))["page"])
	data = run_script(site, doc.page_data_script)
	flat = json.dumps(data, default=str)
	assert "<img" not in flat and "<script" not in flat and "javascript:" not in flat
	assert data["has_records"] and not data["no_records"]
	for record in data["records"]:
		tail = str(record.get("url") or "")[len("/books/") :]
		assert not set('<>"?# /') & set(tail), f"unusable or unsafe link {record['url']!r}"


# ------------------------------------------------------------------ unpublished rows
def test_listing_and_detail_never_show_unpublished_rows(site):  # noqa: F811
	rows = run_script(site, stored(service.create(listing())["page"]).page_data_script)
	assert [r["title"] for r in rows["records"]] == ["Alpha", "Beta"]
	script = stored(service.create(detail())["page"]).page_data_script
	assert run_script(site, script, book="BK-1")["found"]
	for value in ("BK-3", "", None, "missing", ["like", "%"], ["!=", "x"], {"name": "BK-3"}):
		seen = run_script(site, script, book=value)
		assert not seen["found"] and seen["missing"], f"a visitor reached a record with book={value!r}"
		assert "UNPUBLISHED-SECRET" not in json.dumps(seen, default=str)
	assert not run_script(site, script)["found"]


@pytest.mark.parametrize("spec", [
	detail(source={k: v for k, v in detail()["source"].items() if k != "public_filter"}),
	detail(source={**detail()["source"], "key": "published"}),
	detail(route="books/:nope"),
	detail(route="books"),
], ids=["no_filter", "filter_field_as_key", "param_mismatch", "no_param"])  # fmt: skip
def test_detail_needs_its_filter_and_its_parameter(site, spec):  # noqa: F811
	if service.validate(copy.deepcopy(spec))["ok"]:
		script = stored(service.create(spec)["page"]).page_data_script
		for param in ("book", "nope"):
			for value in ("BK-3", "0", 0):
				assert "UNPUBLISHED-SECRET" not in json.dumps(
					run_script(site, script, **{param: value}), default=str
				)
	else:
		refused(site, spec)


# ------------------------------------------------------------------ routes
@pytest.mark.parametrize("route", [
	"login", "Login", "/login", "login/", "app", "app/x", "desk", "api", "api/method/x", "files", "files/x", "private/files/x",
	"assets/x", "builder", "builder/x", "huf", "huf/api/v1/mcp", "studio", "me", "update-password", "<path:p>", ":slug", "<slug>", "", "/", "..", "a/../login",
	"a//b", "a b", "a?x=1", "a#b", "a\nb", "%6cogin", "http://x", "a\\b", "a/<path:rest>", "x" * 300, "*", ".", 5, None, "books/:a:b", "books/:data",
])  # fmt: skip
def test_reserved_catch_all_and_malformed_routes(site, route):  # noqa: F811
	refused(site, simple(route=route))


def test_route_taken_by_any_page(site):  # noqa: F811
	site.put("Builder Page", "p1", route="about-us", published=0, page_title="Mine")
	site.put("Web Page", "w1", route="hello", published=1, title="W")
	for route in ("about-us", "/about-us", "about-us/", "About-Us", "hello", "contact-us"):
		refused(site, simple(route=route))


def test_overlapping_dynamic_routes(site):  # noqa: F811
	service.create(detail())
	site.writes.clear()
	refused(site, detail(route="books/:other", source={**detail()["source"], "detail_route": "books/:other"}))


# ------------------------------------------------------------------ size and shape
def deep(n):
	value: dict = {}
	for _ in range(n):
		value = {"a": value}
	return value


@pytest.mark.parametrize("spec", [
	None, [], "x", 1, {}, {"route": "x"}, simple(archetype="nope"), simple(archetype=["simple"]), simple(sections={}),
	simple(sections="x"), simple(sections=[]), simple(sections=[None]), simple(sections=[{"kind": ["hero"]}]),
	simple(title="x" * 100_000), simple(title=None), simple(title=" "), simple(title=["a"]), simple(meta="x"),
	simple(sections=[{"kind": "statement", "text": "x"}] * 500), simple(sections=[{"kind": "raw_html", "html": "<b>"}]),
	simple(sections=[{"kind": "statement", "text": deep(200)}]), simple(sections=[{"kind": "statement", "text": "x" * 2_000_000}]),
	simple(design=[]), simple(design={"palette": deep(200)}), listing(source=[]), listing(source={**SOURCE, "fields": []}),
	listing(source={**SOURCE, "fields": {"title": "title", "meta": ["author"] * 500}}),
], ids=lambda v: None)  # fmt: skip
def test_malformed_and_oversize_specs_are_contract_errors(site, spec):  # noqa: F811
	refused(site, spec)


def test_all_errors_come_back_in_one_round(site):  # noqa: F811
	errors = refused(
		site,
		listing(route="login", title="", source={**SOURCE, "fields": {"title": "titel"}, "order_by": "x"}),
	)
	paths = " ".join(e["path"] for e in errors)
	assert all(word in paths for word in ("route", "title", "source")) and len(errors) >= 4
	assert "title" in json.dumps([e for e in errors if "titel" in json.dumps(e)])


def test_block_ids_are_unique_and_stable(site):  # noqa: F811
	first = stored(service.create(listing())["page"]).draft_blocks
	site.tables["Builder Page"].clear()
	second = stored(service.create(listing())["page"]).draft_blocks
	assert first == second
	ids = [b["blockId"] for b in walk(json.loads(first) if isinstance(first, str) else first)]
	assert len(ids) == len(set(ids))


def test_same_section_id_twice_never_yields_a_duplicate_block_id(site):  # noqa: F811
	spec = simple(
		{"kind": "statement", "id": "a", "text": "One"}, {"kind": "statement", "id": "a", "text": "Two"}
	)
	if service.validate(copy.deepcopy(spec))["ok"]:
		tree = stored(service.create(spec)["page"]).draft_blocks
		ids = [b["blockId"] for b in walk(json.loads(tree) if isinstance(tree, str) else tree)]
		assert len(ids) == len(set(ids))
