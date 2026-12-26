"""Spec validation, archetype defaults and compilation. No bench needed."""

# ruff: noqa: S101

import json

import pytest

from huf.ai.deskai.builder_authoring import archetypes, schema, service, validator
from huf.ai.deskai.builder_authoring import compile as compiler
from huf.ai.deskai.builder_authoring.errors import MAX_ERRORS, BuilderError, Collector, SpecError
from huf.ai.deskai.contracts import ContractError, user_message
from huf.ai.deskai.tests import builder_engine_fake as fakes


@pytest.fixture(autouse=True)
def site(monkeypatch):
	return fakes.install(monkeypatch)


def problems(spec):
	plan, errors = validator.check_spec(spec)
	assert (plan is None) == bool(errors)
	return {error["path"]: error for error in errors}


def simple(**changes):
	return {"route": "terms", "title": "Terms", "archetype": "simple", "content": {"brand": "Library", "rich_text": "Be kind."}, **changes}


CONTENT = {
	"landing": {"steps": [{"title": "One", "body": "Two"}]}, "about": {"statement": "We lend books."}, "pricing": {"pricing": []},
	"contact": {"contact_facts": {"email": "a@b.test"}}, "article": {"rich_text": "Text"}, "simple": {"rich_text": "Text"},
}  # fmt: skip


@pytest.mark.parametrize("name", schema.ARCHETYPES)
def test_small_params_give_a_complete_page(name):
	spec = {"listing": fakes.listing, "detail": fakes.detail}.get(name)
	spec = spec() if spec else simple(archetype=name, content={"brand": "Library", **CONTENT[name]})
	plan = validator.validate_spec(spec)
	kinds = [section["kind"] for section in plan["sections"]]
	assert (kinds[0], kinds[-1]) == ("nav", "footer") and len(kinds) >= 4
	assert set(archetypes.LAYOUTS[name]["always"]) <= set(kinds)
	assert set(archetypes.LAYOUTS[name]["order"]) <= set(fakes.KINDS)
	tree = compiler.compile_page(plan)
	assert json.dumps(tree) == json.dumps(compiler.compile_page(validator.validate_spec(spec)))
	assert [s["customAttributes"]["id"] for s in tree[0]["children"]] == [s["id"] for s in plan["sections"]]


def test_archetypes_and_examples_agree():
	assert tuple(archetypes.LAYOUTS) == schema.ARCHETYPES
	catalog = archetypes.catalog()
	assert set(catalog["list"]) == set(schema.ARCHETYPES) <= set(catalog["examples"])
	assert service.example("listing")["spec"]["archetype"] == "listing"
	with pytest.raises(BuilderError) as caught:
		service.example("nope")
	assert caught.value.code == "unknown_example" and "listing" in str(caught.value)


def test_landing_ends_on_the_wordmark():
	footer = lambda spec: validator.check_spec(spec)[0]["sections"][-1]  # noqa: E731
	assert archetypes._variant("footer", {}, {}, "landing") == "wordmark"
	assert archetypes._variant("footer", {}, {}, "simple") == "line"
	assert footer(simple())["kind"] == "footer"


def test_refusals_past_the_cap_or_merged_still_count():
	spec = fakes.listing(source={**fakes.SOURCE, "key": "{{ x }}"})
	assert not service.validate(spec)["ok"]
	noise = {f"k{i}": 1 for i in range(80)}
	result = service.validate(fakes.listing(source={**fakes.SOURCE, "key": "nope"}, **noise))
	assert not result["ok"] and len(result["errors"]) == MAX_ERRORS


def test_words_that_look_like_code_are_copy():
	for text in ("Data: 2024 figures", "Learn javascript: the basics", "every one = welcome"):
		assert not problems(simple(content={"brand": "L", "rich_text": text}))


def test_all_problems_come_back_together():
	spec = {
		"route": "Login", "title": "", "archetype": "listng", "meta": {"descripton": "x", "noindex": "no"},
		"design": {"palette": "neon"}, "colour": "red",
		"sections": [{"kind": "heroo"}, {"kind": "cta", "id": "a"}, {"kind": "cta", "id": "a"}, {"kind": "faq", "heading": 5}],
	}  # fmt: skip
	found = problems(spec)
	assert set(found) == {
		"route", "title", "archetype", "meta.descripton", "meta.noindex", "design.palette", "colour",
		"sections[0].kind", "sections[2].id", "sections[3].heading",
	}  # fmt: skip
	assert found["archetype"]["fix"] == "Use 'listing'." and "landing" in found["archetype"]["allowed"]
	assert found["sections[0].kind"]["fix"] == "Use 'hero'."
	for error in found.values():
		assert error["code"] and error["message"]


@pytest.mark.parametrize("text", ["{{ x }}", "{% if %}", "{# note", "a.__class__", "<b>x</b>", "<script>", "</p>", "a\u202eb"])
def test_unsafe_text_is_refused_anywhere_once(text):
	spec = simple(content={"brand": "Library", "rich_text": "ok", "faq": [{"question": "q", "answer": text}]})
	found = problems(spec)
	assert list(found) == ["content.faq[0].answer"]
	assert "title" in problems(simple(title=text))
	assert "meta.description" in problems(simple(meta={"description": text}))


def test_plain_symbols_are_fine():
	assert not problems(simple(content={"brand": "A & B", "rich_text": "5 < 6, {braces} and 100%"}))


@pytest.mark.parametrize("url", ["javascript:alert(1)", " JavaScript:x", "data:text/html,x", "//evil.test", "/a b", 'https://x.test/"x', "ftp://x"])
def test_unsafe_addresses_are_refused(url):
	assert "content.action.href" in problems(simple(content={"brand": "L", "rich_text": "t", "action": {"label": "Go", "href": url}}))
	assert schema.url_problem(url)
	assert "meta.image" in problems(simple(meta={"image": url}))


def test_good_addresses():
	for url in ("/x", "#faq", "https://x.test/a?b=1", "mailto:a@b.test", "tel:+123"):
		assert schema.url_problem(url) is None
	assert schema.url_problem("/private/files/a.png", image=True)[0] == "private_file"


@pytest.mark.parametrize(
	("route", "code"),
	[
		("app/x", "reserved_route"), ("api", "reserved_route"), ("builder/x", "reserved_route"), ("crm/deals", "reserved_route"),
		("a b", "bad_route"), ("../x", "bad_route"), ("a//b", "bad_route"), (":slug", "root_catch_all"),
		("books/:id", "route_variable"), ("", "missing"), (None, "missing"), ("x" * 200, "too_long"), ("taken", "route_taken"),
		("news", "route_taken"), ("apply", "route_taken"),
	],
)  # fmt: skip
def test_route_rules(site, route, code):
	site.hooks["website_route_rules"] = [{"from_route": "/crm/<path:app_path>", "to_route": "crm"}]
	site.add_rows("Builder Page", [{"name": "page-1", "route": "taken", "is_template": 0}])
	site.add_rows("Web Page", [{"name": "w", "route": "news"}])
	site.add_rows("Web Form", [{"name": "f", "route": "apply"}])
	assert code in [error["code"] for error in validator.check_spec(simple(route=route))[1]]


def test_detail_routes(site):
	assert problems(fakes.detail(route="books"))["route"]["code"] == "route_variable"
	assert problems(fakes.detail(route="books/:name"))["route"]["code"] == "reserved_variable"
	site.add_rows("Builder Page", [{"name": "page-1", "route": "books/<slug>", "is_template": 0}])
	assert problems(fakes.detail())["route"]["code"] == "route_taken"


def test_sources_and_sections_must_fit():
	assert problems({"route": "a", "title": "A", "archetype": "listing"})["source"]["code"] == "missing"
	bare = {"route": "a", "title": "A", "archetype": "simple"}
	assert problems({**bare, "sections": [{"kind": "collection"}]})["sections[0]"]["code"] == "needs_source"
	assert problems({**fakes.listing(), "sections": [{"kind": "record_header"}]})["sections[0]"]["code"] == "needs_source"
	assert problems({**fakes.listing(), "sections": [{"kind": "hero"}]})["sections"]["code"] == "missing_section"
	unused = {**bare, "source": fakes.SOURCE, "sections": [{"kind": "hero"}]}
	assert problems(unused)["source"]["code"] == "unused_source"


def test_thin_content_and_missing_brand():
	found = problems({"route": "a", "title": "A", "archetype": "landing"})
	assert found["content"]["code"] == "thin_page" and found["content.brand"]["code"] == "missing"
	assert problems(simple(content={"brand": "L", "rich_text": "t", "featres": []}))["content.featres"]["fix"] == "Use 'features'."
	assert problems(simple(content=[]))["content"]["code"] == "wrong_type"


def test_default_ids_stay_unique():
	sections = [{"kind": "faq"}, {"kind": "faq"}, {"kind": "faq", "id": "faq-2"}, {"kind": "page_header"}]
	plan = validator.validate_spec({"route": "a", "title": "A", "sections": sections})
	assert [s["id"] for s in plan["sections"]] == ["faq", "faq-3", "faq-2", "page-header"]


def test_form_sections_need_a_published_web_form(site):
	site.add_rows("Web Form", [{"name": "Join", "route": "join", "published": 1}, {"name": "Old", "route": "old", "published": 0}])
	spec = simple(archetype="contact", content={"brand": "L", "form_link": {"web_form": "Join", "route": "https://evil.test"}})
	form = next(s for s in validator.validate_spec(spec)["sections"] if s["kind"] == "form_link")
	assert form["route"] == "/join"
	spec["content"]["form_link"]["web_form"] = "Old"
	assert problems(spec)["content.form_link.web_form"]["allowed"] == ["Join"]


def test_not_a_spec():
	for value in (None, [], "nope", 5):
		assert problems(value)["spec"]["code"] == "wrong_type"
	assert problems(simple(title="x" * 70_000))["spec"]["code"] == "too_large"
	assert not problems(json.dumps(simple()))


def test_error_objects():
	collector = Collector()
	collector.error("a", "x", "Bad.", "Use b.", ["b"])
	collector.error("a", "x", "Bad.", "Use b.", ["b"])
	with pytest.raises(SpecError) as caught:
		collector.raise_if_any()
	assert isinstance(caught.value, ContractError) and len(caught.value.errors) == 1
	assert user_message(caught.value) == str(caught.value) == "a: Bad. Use b. Allowed: b."
	for i in range(200):
		collector.error(str(i), "x", "y")
	assert len(collector.errors) == MAX_ERRORS
	assert BuilderError("stale_revision", "Old.").code == "stale_revision"


def block(**kw):
	return {"blockId": "a", "element": "div", "children": [], **kw}


@pytest.mark.parametrize(
	"broken",
	[
		block(element="script"),
		block(rawStyles={}),
		block(innerHTML="{{ x }}"),
		block(innerHTML="<img onerror=x>"),
		block(baseStyles={"color": "var(--x"}),
		block(baseStyles={"width": 100}),
		block(attributes={"onclick": "x"}),
		block(attributes={"href": "javascript:x"}),
		block(dynamicValues=[{"key": "record.title", "property": "innerHTML", "type": "key"}]),
		block(visibilityCondition={"key": "is_admin"}),
		block(isRepeaterBlock=True, dataKey={"key": "records"}),
		block(children=[block()]),
	],
)
def test_broken_trees_never_leave_the_compiler(broken):
	assert compiler.block_problems([broken], {"mode": "list"})
	with pytest.raises(BuilderError) as caught:
		compiler.refuse_broken(compiler.block_problems([broken], {"mode": "list"}))
	assert caught.value.code == "compile_failed"


def test_root_and_ids():
	tree = compiler.compile_page(validator.validate_spec(simple()))
	assert (tree[0]["blockId"], tree[0]["originalElement"]) == ("root", "body")
	ids = [b["blockId"] for b in compiler.walk(tree)]
	assert len(ids) == len(set(ids)) and compiler.block_id("terms", "nav") in ids
	assert compiler.tree_problems([block()]) and compiler.tree_problems([*tree, *tree])
	with pytest.raises(ValueError, match="unknown block keys"):
		compiler.CompileContext("a", None, None, {}).block("x", "div", rawStyles={})


def test_catalog_is_complete():
	catalog = service.catalog()
	assert set(catalog) == {"spec", "archetypes", "sections", "design", "patch_ops"}
	assert set(catalog["sections"]) == set(fakes.KINDS)
	assert catalog["patch_ops"]["set_style"] == ["block", "style", "device?"]
