"""Every text, link and image slot of every section kind and variant against hostile values."""

# ruff: noqa: S101

from __future__ import annotations

import copy
import json

import frappe
import pytest

service = pytest.importorskip("huf.ai.deskai.builder_authoring.service")
REGISTRY = pytest.importorskip("huf.ai.deskai.builder_authoring.sections").REGISTRY

from huf.ai.deskai.tests.test_builder_adversarial_env import site
from huf.ai.deskai.tests.test_builder_adversarial_scan import tree_problems, walk
from huf.ai.deskai.tests.test_builder_adversarial_spec import (
	PAYLOADS,
	URLS,
	detail,
	inert,
	leaves,
	listing,
	put,
	refused,
	simple,
	stored,
)

LINK = {"label": "Read on", "href": "/more"}
PICTURE = {"src": "/files/a.png", "alt": "A shelf"}
HEAD = {"heading": "Heading", "lead": "Lead text."}
RECORD = {
	"collection": listing,
	"record_header": detail,
	"record_body": detail,
	"facts": detail,
	"not_found": detail,
}
FULL = {
	"nav": {"brand": "Acme", "logo": PICTURE, "home": LINK, "links": [LINK], "action": LINK},
	"footer": {"brand": "Acme", "note": "Note.", "columns": [{"title": "More", "links": [LINK]}], "links": [LINK], "legal": "Legal"},
	"hero": {**HEAD, "kicker": "Pune", "actions": [LINK], "image": PICTURE, "points": [{"title": "A", "body": "B"}, {"title": "C", "body": "D"}]},
	"page_header": {**HEAD, "actions": [LINK]},
	"statement": {"text": "We lend books.", "label": "Label", "body": "Body.", "action": LINK},
	"features": {**HEAD, "items": [{"title": "A", "body": "B", "link": LINK}, {"title": "C", "body": "D", "link": LINK}]},
	"showcase": {**HEAD, "items": [{"image": PICTURE, "title": "A", "caption": "B", "href": "/a"}] * 2},
	"steps": {**HEAD, "items": [{"title": "A", "body": "B"}, {"title": "C", "body": "D"}]},
	"stats": {**HEAD, "items": [{"value": "12", "label": "A"}, {"value": "13", "label": "B"}], "source_note": "Our register"},
	"quotes": {"heading": "H", "items": [{"text": "Good.", "name": "A", "role": "B"}], "source_note": "Survey"},
	"collection": {**HEAD, "empty": {"heading": "None", "body": "Later.", "action": LINK}},
	"record_header": {"back": LINK, "actions": [LINK], "note": "Note"},
	"record_body": {"heading": "About"},
	"facts": {"heading": "Facts", "items": [{"label": "Pages", "value": "200"}]},
	"pricing": {**HEAD, "tiers": [{"name": "A", "price": "5 EUR", "period": "month", "summary": "S", "includes": ["x"], "action": LINK}], "note": "N"},
	"faq": {**HEAD, "items": [{"question": "Q", "answer": "A"}, {"question": "R", "answer": "B"}]},
	"team": {**HEAD, "items": [{"name": "A", "role": "B", "bio": "C", "image": PICTURE, "href": "/a"}]},
	"timeline": {**HEAD, "items": [{"date": "2020", "title": "A", "body": "B"}, {"date": "2021", "title": "C", "body": "D"}]},
	"contact_facts": {**HEAD, "email": "a@example.com", "phone": "+91 1234", "address": "Road 1", "map": "/map", "hours": [{"days": "Mon", "time": "9-5"}]},
	"form_link": {"heading": "Write", "body": "B", "label": "Open form", "web_form": "contact-us", "note": "N"},
	"rich_text": {"heading": "H", "body": "## Title\n\nText **bold** [link](/x)\n\n- one\n- two\n\n> quote", "aside": [{"label": "L", "value": "V"}]},
	"cta": {"heading": "Come by", "body": "B", "actions": [LINK]},
	"media": {"image": PICTURE, "caption": "C", "ratio": "wide"},
	"not_found": {"heading": "Gone", "body": "B", "actions": [LINK]},
	"product_ui": {**HEAD, "action": LINK, "note": "Sample", "screen": {"title": "Queue", "figures": [{"label": "Open", "value": "12"}]}, "points": ["A point", "Another"]},
	"logo_strip": {"heading": "H", "items": [{"name": "Acme"}, {"name": "Globex"}]},
	"service_list": {**HEAD, "action": LINK, "items": [{"title": "A", "body": "B", "covers": ["x"], "href": "/a"}, {"title": "C", "body": "D", "covers": ["y"]}]},
	"comparison": {**HEAD, "note": "N", "options": [{"name": "A", "note": "1", "featured": True}, {"name": "B", "note": "2"}], "rows": [{"label": "X", "values": [True, False]}, {"label": "Y", "values": ["a", "b"]}]},
	"integrations": {**HEAD, "action": LINK, "items": [{"name": "A", "note": "n", "href": "/a"}, {"name": "B", "note": "m"}, {"name": "C", "note": "k"}], "groups": [{"title": "G", "names": ["A"]}, {"title": "H", "names": ["B"]}]},
}  # fmt: skip
PLAN = FULL["pricing"]["tiers"][0]
VARIANT = {
	("pricing", "columns"): {"tiers": [PLAN, {**PLAN, "name": "B"}]},
	("quotes", "pair"): {
		"items": [{"text": "Good.", "name": "A", "role": "B"}, {"text": "Fine.", "name": "C"}]
	},
	("statement", "large"): {"label": None},
	("features", "rows"): {"items": [{"title": "A", "body": "B", "image": PICTURE}, {"title": "C", "body": "D", "image": PICTURE}]},
	("contact_facts", "offices"): {"offices": [{"name": "A", "address": "Road 1"}, {"name": "B", "note": "Head office", "address": "Road 2"}]},
	("logo_strip", "credentials"): {"items": [{"name": "ISO", "note": "quality"}, {"name": "CE"}]},
	("integrations", "list"): {"items": None},
	("integrations", "grid"): {"groups": None},
}  # a variant that takes other slots than the common case


def filled(kind, variant=None):
	module = REGISTRY[kind]
	variant = variant or module.VARIANTS[0]
	section = {
		"kind": kind,
		"id": "part",
		"variant": variant,
		**FULL[kind],
		**VARIANT.get((kind, variant), {}),
	}
	return {key: value for key, value in section.items() if value is not None}


URL_SLOTS = ("href", "src", "map", "route")
CASES = [(kind, variant) for kind, module in sorted(REGISTRY.items()) for variant in module.VARIANTS]


def page(section):
	build = RECORD.get(section["kind"], simple)
	if build is simple:
		return simple(section)
	first = (
		{"kind": "collection", "id": "all"} if build is listing else {"kind": "record_header", "id": "top"}
	)
	parts = [section] if section["kind"] == first["kind"] else [first, section]
	return build(sections=parts)


def test_every_kind_has_a_case():
	assert set(REGISTRY) == set(FULL)


@pytest.mark.parametrize(("kind", "variant"), CASES)
def test_full_sections_are_accepted_with_every_slot(site, kind, variant):  # noqa: F811
	spec = page(filled(kind, variant))
	result = service.validate(copy.deepcopy(spec))
	assert result["errors"] == [], json.dumps(result["errors"])[:800]
	assert inert(site, spec)


@pytest.mark.parametrize(("kind", "variant"), CASES)
def test_hostile_text_in_any_slot(site, kind, variant):  # noqa: F811
	section = filled(kind, variant)
	for path in leaves(section):
		if path[0] == "kind":
			continue
		for payload in PAYLOADS.values():
			site.tables["Builder Page"].clear()
			site.writes.clear()
			inert(site, page(put(section, path, payload)))


@pytest.mark.parametrize("kind", sorted(FULL))
def test_hostile_addresses_in_link_and_image_slots(site, kind):  # noqa: F811
	section = filled(kind)
	for path in leaves(section):
		if path[-1] in URL_SLOTS:
			for value in URLS:
				refused(site, page(put(section, path, value)))


@pytest.mark.parametrize(
	"target",
	[
		*(u for u in URLS if " " not in u and "\n" not in u and "\t" not in u and ")" not in u),
		"javascript:alert`1`",
		"data:text/html;base64,PHM+",
	],
)
def test_links_inside_long_text(site, target):  # noqa: F811
	def body(text):
		return simple({"kind": "rich_text", "id": "part", "body": text})

	refused(site, body(f"See [this]({target}) now."))
	refused(site, body(f"- [this]({target})"))
	for text in (
		f"[a\n\n](/b[this]({target})",  # one link to a checker that reads the whole text, another per paragraph
		f"[a\n- ](/b[this]({target})",
		f"[a\n> ](/b[this]({target})",
		f"**[a**]({target})",
		f"*x [a](/b*[c]({target})",
	):
		site.tables["Builder Page"].clear()
		site.writes.clear()
		inert(site, body(text))


@pytest.mark.parametrize(
	"body",
	[
		pytest.param("[" * 7000, id="brackets"),
		"*" * 7000,
		"**a" * 2000,
		"[a](" * 1500,
		"# " * 3000,
		"> " * 3000,
		"*a" * 3500,
		"1. " * 2500,
	],
)
def test_long_text_parsing_stays_fast(site, body):  # noqa: F811
	import time

	start = time.perf_counter()
	inert(site, simple({"kind": "rich_text", "id": "part", "body": body}))
	assert time.perf_counter() - start < 3


@pytest.mark.parametrize(
	"form", ["draft-form", "missing", "../login", "contact-us?x=1", "javascript:alert(1)"]
)
def test_form_link_needs_a_published_web_form(site, form):  # noqa: F811
	section = {"kind": "form_link", "id": "part", "heading": "H", "label": "Open", "web_form": form}
	refused(site, simple(section))


def test_form_link_cannot_point_elsewhere(site):  # noqa: F811
	section = {
		"kind": "form_link",
		"id": "part",
		"heading": "H",
		"label": "Open",
		"web_form": "contact-us",
		"route": "/login",
	}
	if service.validate(simple(section))["ok"]:
		tree = json.loads(stored(service.create(simple(section))["page"]).draft_blocks)
		links = [b["attributes"].get("href") for b in walk(tree) if b["element"] == "a"]
		assert links == ["/contact-us"], links


@pytest.mark.parametrize("kind", sorted(FULL))
@pytest.mark.parametrize("wrong", [5, True, [], {}, [[]], None, {"a": {"b": 1}}])
def test_wrong_types_never_escape_as_exceptions(site, kind, wrong):  # noqa: F811
	section = filled(kind)
	for slot in FULL[kind]:
		site.tables["Builder Page"].clear()
		site.writes.clear()
		inert(site, page({**section, slot: wrong}))


@pytest.mark.parametrize(
	"name", ["part\n", "Part", "a b", "a'", "", 5, None, ["a"], "x" * 300, 'a"onclick=1', "records"]
)
def test_section_ids_are_safe_attribute_values(site, name):  # noqa: F811
	spec = simple({"kind": "statement", "id": name, "text": "Hello"})
	if service.validate(copy.deepcopy(spec))["ok"]:
		tree = json.loads(stored(service.create(spec)["page"]).draft_blocks)
		used = tree[0]["children"][0]["customAttributes"]["id"]
		assert used == used.strip() and not set(used) & set("\n\"' <>")
	else:
		refused(site, spec)


def test_scanner_sees_a_link_made_by_long_text():
	block = {"blockId": "x", "element": "p", "innerHTML": '<a href="data:text/html,x">y</a>'}
	assert tree_problems([block]) and frappe
