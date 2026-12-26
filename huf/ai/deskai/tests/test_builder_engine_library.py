"""The engine with the real design and section library: every archetype validates, compiles and can be patched."""

# ruff: noqa: S101

import json

import pytest

pytest.importorskip("huf.ai.deskai.builder_authoring.sections", reason="section library not present")

from huf.ai.deskai.builder_authoring import archetypes, schema, service, validator
from huf.ai.deskai.builder_authoring import compile as compiler
from huf.ai.deskai.builder_authoring.read import BUDGET
from huf.ai.deskai.tests import builder_engine_fake as fakes

LINK = {"label": "Visit", "href": "/visit"}
PICTURE = {"src": "/files/a.jpg", "alt": "Reading room"}
PAIR = [{"title": "Borrow", "body": "Three books for a month."}, {"title": "Return", "body": "Any branch will do."}]
FULL = {
	"brand": "City Library", "links": [LINK], "action": LINK, "legal": "City Library 2026", "lead": "Open to everybody.",
	"statement": "We lend books to anyone who asks.", "features": PAIR, "steps": PAIR,
	"showcase": [{"image": PICTURE}, {"image": PICTURE}],
	"stats": {"items": [{"value": "12", "label": "Branches"}, {"value": "9", "label": "Vans"}], "source_note": "Annual report 2025"},
	"quotes": {"items": [{"text": "Quiet and warm.", "name": "Ada"}], "source_note": "Guest book"},
	"pricing": [{"name": "Adult", "price": "10"}, {"name": "Child", "price": "0"}],
	"faq": [{"question": "Can I renew?", "answer": "Yes, twice."}, {"question": "Is there parking?", "answer": "Behind the hall."}],
	"cta": {"heading": "Come and read"}, "media": {"image": PICTURE}, "rich_text": "## Rules\n\nBe **kind**.",
	"timeline": [{"date": "1901", "title": "Opened"}, {"date": "1950", "title": "Extended"}],
	"team": [{"name": "Ada", "role": "Librarian"}], "contact_facts": {"email": "desk@library.test"},
}  # fmt: skip


@pytest.fixture(autouse=True)
def site(monkeypatch):
	return fakes.install(monkeypatch, real_sections=True)


def spec_for(name, content):
	made = {"listing": fakes.listing, "detail": fakes.detail}.get(name)
	made = made() if made else {"route": "page", "title": "The library", "archetype": name}
	return {**made, "content": content}


@pytest.mark.parametrize("name", schema.ARCHETYPES)
@pytest.mark.parametrize("much", [True, False])
def test_archetypes_build_with_the_library(site, name, much):
	layout = archetypes.LAYOUTS[name]
	kinds = [k for k in layout["order"] if k in FULL and (much or k in layout["always"] or k == (layout.get("needs") or [None])[0])]
	content = {key: FULL[key] for key in (*(archetypes.SHARED if much else ("brand",)), *kinds) if key in FULL}
	checked = service.validate(spec_for(name, content))
	assert checked["ok"], checked["errors"]
	assert len(checked["outline"].encode()) <= BUDGET
	made = service.create(spec_for(name, content))
	assert made["digest"] == checked["digest"]
	assert service.read(made["page"])["provenance"] == "huf"


def test_archetype_kinds_and_shortcuts_exist():
	kinds = validator.registry()
	for layout in archetypes.LAYOUTS.values():
		assert set(layout["order"]) <= set(kinds)
	for kind, slot in {**archetypes.LIST_SLOT, **archetypes.TEXT_SLOT}.items():
		assert slot in kinds[kind].SLOTS
	json.dumps(service.catalog())


def test_unsafe_copy_gives_one_error_with_the_content_path(site):
	spec = spec_for("simple", {"brand": "L", "rich_text": "{{ frappe }}"})
	assert [e["path"] for e in service.validate(spec)["errors"]] == ["content.rich_text"]
	spec = spec_for("landing", {"brand": "L", "faq": [{"question": "<b>Q</b>", "answer": "A"}, {"question": "Q"}], "steps": PAIR})
	assert [e["path"] for e in service.validate(spec)["errors"]] == ["content.faq[0].question", "content.faq[1].answer"]


def test_sections_can_be_replaced_with_library_sections(site):
	made = service.create(spec_for("listing", {"brand": "L"}))
	ops = [
		{"op": "replace_section", "block": "collection", "section": {"kind": "collection", "variant": "rows"}},
		{"op": "insert_section", "section": {"kind": "faq", "heading": "Questions", "items": FULL["faq"]}},
	]
	out = service.patch(made["page"], made["revision"], ops)
	page = site.tables["Builder Page"][made["page"]]
	assert len(out["diff"]) == 2
	assert not compiler.tree_problems(json.loads(page["draft_blocks"]), {"mode": "list"})


def test_record_body_is_bound_to_the_body_field(site):
	spec = fakes.detail()
	spec["source"]["fields"].update(summary="notes", body="blurb")
	made = service.create(spec)
	page = site.tables["Builder Page"][made["page"]]
	assert '"body": esc(plain(' in page["page_data_script"]
	keys = [v["key"] for b in compiler.walk(json.loads(page["draft_blocks"])) for v in b.get("dynamicValues") or []]
	assert "record.body" in keys


@pytest.mark.parametrize("where", ["title", "hero", "collection"])
def test_count_shows_on_whichever_section_asks(site, where):
	content = {"brand": "L", **({"count_label": "books here"} if where == "title" else {"collection": {"count_label": "books here"}})}
	spec = spec_for("listing", content)
	if where == "hero":
		spec = {**spec, "sections": [{"kind": "hero", "heading": "Read", "count_label": "books here"}, {"kind": "collection"}]}
	made = service.create(spec)
	page = site.tables["Builder Page"][made["page"]]
	assert "' books here'" in page["page_data_script"]
	bound = [v["key"] for b in compiler.walk(json.loads(page["draft_blocks"])) for v in b.get("dynamicValues") or []]
	assert bound.count("count_text") == 1


def test_new_section_follows_the_look_of_a_hand_built_page(site):
	heading = {"blockId": "habcd2", "element": "h2", "innerHTML": "Ours", "baseStyles": {"fontFamily": "Lora", "fontSize": "40px"}}
	tree = [{"blockId": "root", "element": "div", "originalElement": "body", "baseStyles": {"backgroundColor": "var(--t1)"},
		"children": [{"blockId": "habcd1", "element": "section", "children": [heading]}]}]  # fmt: skip
	site.add_meta("Builder Token", "Builder", [("value", "Data")])
	site.add_rows("Builder Token", [{"name": "t1", "type": "Color", "value": "#FFFDF5"}])
	site.add_rows("Builder Page", [{"name": "page-hand", "page_title": "Ours", "route": "ours", "published": 1, "blocks": json.dumps(tree), "creation": site.stamp(), "modified": site.stamp()}])  # fmt: skip
	section = {"kind": "collection", "heading": "On the shelf", "count_label": "books"}
	op = {"op": "insert_section", "section": section, "source": fakes.SOURCE}
	service.patch("page-hand", service.read("page-hand")["revision"], [op])
	made = json.loads(site.tables["Builder Page"]["page-hand"]["draft_blocks"])[0]["children"][1]
	text = json.dumps(made)
	assert '"fontFamily": "Lora"' in text and "var(--t1)" in text
	keys = [v["key"] for b in compiler.walk([made]) for v in b.get("dynamicValues") or []]
	assert any(key.startswith("huf_") and key.endswith(".count_text") for key in keys)
	assert service.inspect()["design"] is None
