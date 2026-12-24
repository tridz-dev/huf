"""Section library: every kind and variant compiles to one sound block subtree."""

import json
import re

import pytest

from huf.ai.deskai.builder_authoring import design
from huf.ai.deskai.builder_authoring.sections import REGISTRY, describe
from huf.ai.deskai.builder_authoring.sections._copy import inline
from huf.ai.deskai.quality.builder_checks import check_page
from huf.ai.deskai.tests.builder_section_samples import (
	DETAIL,
	LIST,
	SAMPLES,
	Ctx,
	cases,
	compiled,
	page,
	sample,
	walk,
)

KINDS = set(
	"nav footer hero page_header statement features showcase steps stats quotes collection record_header record_body facts "
	"pricing faq team timeline contact_facts form_link rich_text cta media not_found product_ui logo_strip service_list "
	"comparison integrations".split()
)
SHORTHAND = re.compile(
	r"^(border(Top|Right|Bottom|Left|Width|Style|Color|Radius)?|padding|margin|inset|gap|flex|flexFlow|font|background|outline"
	r"|grid(Area|Column|Row|Template)?|overflow|transition|listStyle|textDecoration|placeItems)$"
)
MAPS = ("baseStyles", "tabletStyles", "mobileStyles")
PRESETS = [{"palette": p, "type": t} for p in design.PALETTES for t in design.TYPES]


def errors(kind, source=None, **raw):
	ctx = Ctx(source)
	REGISTRY[kind].validate({"kind": kind, **raw}, ctx)
	return {(e["path"], e["code"]) for e in ctx.errors}


def test_registry_covers_the_contract():
	assert set(REGISTRY) == KINDS
	for kind, entry in describe().items():
		assert 1 <= len(entry["variants"]) <= 5, kind  # features has five; more than that needs a reason
		assert all(isinstance(spec, str) and spec for spec in entry["slots"].values()), kind
	json.dumps(describe())


@pytest.mark.parametrize("kind,variant", cases())
def test_section_block_contract(kind, variant):
	tree, ctx = compiled(kind, variant)
	assert len(set(ctx.paths)) == len(ctx.paths)
	assert tree["blockName"] and tree["customAttributes"]["data-section"] == f"{kind}:{variant}"
	assert tree["element"] in {"section", "header", "footer"}
	for block in walk(tree):
		for key, value in ((k, v) for m in MAPS for k, v in block[m].items()):
			prop = key.rpartition(":")[2]
			assert not SHORTHAND.match(prop), (kind, variant, key)
			assert isinstance(value, str) and value and value.count("(") == value.count(")"), (key, value)
			assert not re.search(r"[;{}<>]", value), (key, value)
		if block.get("isRepeaterBlock"):
			assert len(block["children"]) == 1 and block["dataKey"]["key"] == "records"
		if block["element"] in {"a", "summary"}:
			assert "focus-visible:outlineStyle" in block["baseStyles"]
		if block["element"] == "a":
			assert block["attributes"]["href"] not in {"", "#"}


@pytest.mark.parametrize("kind,variant", cases())
def test_section_is_deterministic(kind, variant):
	assert compiled(kind, variant)[0] == compiled(kind, variant)[0]


@pytest.mark.parametrize("spec", PRESETS, ids=lambda s: f"{s['palette']}-{s['type']}")
def test_every_section_reads_well_in_every_preset(spec):
	for kind, variant in cases():
		for tone in design.TONES:
			found = check_page(
				page(compiled(kind, variant, spec, tone=tone)[0]), meta={"title": "T", "description": "D"}
			)
			assert [f for f in found if f["check"] not in {"h1_count"}] == [], (kind, variant, tone)


def test_collection_binds_records_and_hides_empty_state():
	tree, _ = compiled("collection", "rows")
	blocks = list(walk(tree))
	assert {b["visibilityCondition"]["key"] for b in blocks if b.get("visibilityCondition")} >= {
		"has_records",
		"no_records",
	}
	bound = {v["key"] for b in blocks for v in b.get("dynamicValues") or []}
	assert bound == {"title", "summary", "image", "url", "meta_1", "meta_2"}


def test_records_without_a_detail_page_are_not_links():
	ctx = Ctx({**LIST, "detail_route": None})
	tree = REGISTRY["collection"].compile(
		REGISTRY["collection"].validate(sample("collection", "rows"), ctx), ctx
	)
	assert not [b for b in walk(tree) if b["element"] == "a"]


def test_detail_sections_have_found_and_missing_states():
	assert compiled("record_header", "plain")[0]["visibilityCondition"]["key"] == "found"
	assert compiled("facts", "table")[0]["visibilityCondition"]["key"] == "found"
	assert compiled("not_found", "plain")[0]["visibilityCondition"]["key"] == "missing"
	labels = [b.get("innerHTML") for b in walk(compiled("facts", "table")[0])]
	assert "SKU" in labels and "Frame size" in labels


def test_summary_is_printed_once_when_the_body_shows_it():
	for others, expected in (([], True), ([{"kind": "record_body", "id": "b"}], False)):
		ctx = Ctx(DETAIL)
		section = REGISTRY["record_header"].validate(sample("record_header", "plain"), ctx)
		ctx.page = {"sections": [section, *others]}
		keys = [
			v["key"]
			for b in walk(REGISTRY["record_header"].compile(section, ctx))
			for v in b.get("dynamicValues") or []
		]
		assert ("record.summary" in keys) is expected


def test_statement_carries_the_h1_only_without_another_title():
	for others, tag in (([], "h1"), ([{"kind": "hero", "id": "hero"}], "h2")):
		ctx = Ctx()
		section = REGISTRY["statement"].validate(sample("statement", "large"), ctx)
		ctx.page = {"sections": [*others, section]}
		assert tag in {b["element"] for b in walk(REGISTRY["statement"].compile(section, ctx))}


def test_copy_is_escaped_and_rich_text_becomes_native_blocks():
	tree, _ = compiled("cta", "band", heading="Fish & chips")
	assert "Fish &amp; chips" in [b.get("innerHTML") for b in walk(tree)]
	text, _ = compiled(
		"rich_text", "article", body='## A & B\n\nSee [the "map"](/map) and **stop**.\n\n1. One\n2. Two'
	)
	html = {b["element"]: b.get("innerHTML") for b in walk(text)}
	assert html["h2"] == "A &amp; B" and html["li"] == "Two"
	assert '<a href="/map">the &quot;map&quot;</a> and <strong>stop</strong>' in html["p"]


def test_validation_reports_every_problem_at_once():
	found = errors(
		"hero",
		heading="Hi {{ x }}",
		variant="splitt",
		hedding="x",
		actions=[{"label": "Go", "href": "javascript:alert(1)"}],
	)
	assert found == {
		("sections[0].variant", "unknown_variant"),
		("sections[0].hedding", "unknown_slot"),
		("sections[0].heading", "template_syntax"),
		("sections[0].actions[0].href", "bad_link"),
	}


@pytest.mark.parametrize(
	"kind,raw,code",
	[
		("stats", {"items": [{"value": "1", "label": "a"}] * 2}, "missing_slot"),
		("quotes", {"items": [{"text": "a", "name": "b"}]}, "missing_slot"),
		("hero", {"heading": "A", "variant": "full_bleed"}, "missing_slot"),
		("collection", {}, "needs_source"),
		("contact_facts", {}, "missing_slot"),
		("cta", {"heading": "<b>A</b>", "actions": [{"label": "Go", "href": "/a"}]}, "html_in_text"),
		("cta", {"heading": "A", "actions": [{"label": "Go", "href": "#"}]}, "bad_link"),
		("media", {"image": {"src": "javascript:x", "alt": "a"}}, "bad_image"),
		("rich_text", {"body": "[a](javascript:x)"}, "bad_link"),
		("nav", {"brand": "A", "id": "Not OK"}, "bad_id"),
		("pricing", {"tiers": [{"name": "a", "price": "1", "featured": True}] * 2}, "bad_count"),
	],
)
def test_validation_refuses(kind, raw, code):
	assert code in {c for _, c in errors(kind, **raw)}


def on_page(*raws, at=-1):
	"""Compile one section with the rest of the page known to it."""
	ctx = Ctx()
	made = [
		REGISTRY[r["kind"]].validate({**SAMPLES[r["kind"]], "id": f"s{i}", **r}, ctx)
		for i, r in enumerate(raws)
	]
	assert ctx.errors == []
	ctx.page = {"sections": made}
	return REGISTRY[made[at]["kind"]].compile(made[at], ctx)


def test_surface_bands_do_not_merge():
	quote, cta = {"kind": "quotes", "variant": "single"}, {"kind": "cta", "variant": "split"}
	tone = design.resolve().tone
	assert on_page(cta)["baseStyles"]["backgroundColor"] == tone("surface")["bg"]
	assert on_page(quote, cta)["baseStyles"]["backgroundColor"] == tone("paper")["bg"]
	assert (
		on_page(quote, cta, {**cta, "id": "last"})["baseStyles"]["backgroundColor"] == tone("surface")["bg"]
	)


def test_line_footer_is_ruled_only_under_the_same_tone():
	def ruled(above):
		tree = on_page(above, {"kind": "footer", "variant": "line"})
		return any("borderTopWidth" in b["baseStyles"] for b in walk(tree))

	assert ruled({"kind": "statement"}) and not ruled({"kind": "cta", "variant": "band"})


def test_five_facts_share_one_row():
	items = [{"label": f"L{i}", "value": "1"} for i in range(5)]
	tree, _ = compiled("facts", "strip", items=items)
	cells = next(b for b in walk(tree) if b["element"] == "dl")
	assert cells["baseStyles"]["gridTemplateColumns"].count("minmax") == 5
	assert cells["children"][-1]["tabletStyles"]["gridColumnEnd"] == "span 2"


def test_long_brand_shrinks_on_phones():
	def size(brand):
		tree, _ = compiled("nav", "bar", brand=brand)
		return next(b for b in walk(tree) if b.get("innerHTML") == brand)["mobileStyles"]["fontSize"]

	assert size("Harbour") == "22px" and size("Harbour Cycles and Repairs") < "22px"


def test_links_are_decided_when_the_text_is_rendered():
	assert inline("[a](data:text/html,x) [b](//evil.example) [c](/\\evil.example)") == "a b c"
	assert inline("**see [the *new* map](/a*b*c)**") == (
		'<strong>see <a href="/a*b*c">the <em>new</em> map</a></strong>'
	)
	assert ("sections[0].body", "bad_link") in errors("rich_text", body="[a\n\n](/b[this](data:text/html,x)")


@pytest.mark.parametrize("url", ["/\\evil.example", "https:\\\\evil.example", "/a\\b", "//evil.example"])
def test_backslash_addresses_are_refused(url):
	assert ("sections[0].map", "bad_link") in errors("contact_facts", email="a@b.co", map=url)
	assert "bad_image" in {c for _, c in errors("media", image={"src": url, "alt": "x"})}


def with_source(kind, source, **raw):
	ctx = Ctx(source)
	section = REGISTRY[kind].validate({"kind": kind, **SAMPLES[kind], **raw}, ctx)
	assert ctx.errors == []
	return section, list(walk(REGISTRY[kind].compile(section, ctx)))


@pytest.mark.parametrize(
	"kind,variant", [c for c in cases() if c[0] in {"hero", "page_header", "collection"}]
)
def test_count_label_shows_the_live_count(kind, variant):
	section, blocks = with_source(
		kind, {**LIST, "keys": {"count_text": "books_count_text"}}, variant=variant, count_label="on loan"
	)
	count = [b for b in blocks if any(v["key"] == "books_count_text" for v in b.get("dynamicValues") or [])]
	assert section["count_label"] == "on loan" and len(count) == 1
	assert count[0]["visibilityCondition"]["key"] == "books_count_text"
	if kind != "collection":
		for source in (None, DETAIL):
			assert ("sections[0].count_label", "needs_source") in errors(
				kind, source, **SAMPLES[kind], count_label="x"
			)


def test_a_list_reads_its_own_keys():
	keys = {name: f"books_{name}" for name in ("records", "has_records", "no_records", "count_text")}
	_, blocks = with_source("collection", {**LIST, "keys": keys})
	used = {b["visibilityCondition"]["key"] for b in blocks if b.get("visibilityCondition")}
	assert {"books_has_records", "books_no_records"} <= used
	assert [b["dataKey"]["key"] for b in blocks if b.get("isRepeaterBlock")] == ["books_records"]


def test_card_columns_and_status():
	_, blocks = with_source("collection", LIST, variant="grid", columns=4, status=True)
	grid = next(b for b in blocks if b.get("isRepeaterBlock"))
	assert grid["baseStyles"]["gridTemplateColumns"].count("minmax") == 4
	last = [b for b in blocks if any(v["key"] == "meta_2" for v in b.get("dynamicValues") or [])]
	assert len(last) == 1 and last[0]["baseStyles"]["marginTop"] == "auto"
	assert ("sections[0].columns", "unused_slot") in errors("collection", LIST, columns=3)
	assert ("sections[0].columns", "out_of_range") in errors("collection", LIST, variant="grid", columns=5)


@pytest.mark.parametrize("variant", REGISTRY["footer"].VARIANTS)
def test_footer_with_only_a_note_and_links(variant):
	ctx = Ctx()
	raw = {
		"kind": "footer",
		"variant": variant,
		"brand": "Harbour",
		"note": "Open daily.",
		"links": [{"label": "Rentals", "href": "/rentals"}],
	}
	section = REGISTRY["footer"].validate(raw, ctx)
	shown = [b.get("innerHTML") for b in walk(REGISTRY["footer"].compile(section, ctx))]
	assert ctx.errors == [] and {"Open daily.", "Rentals"} <= set(shown)


def test_a_long_footer_word_gets_the_full_width_of_a_phone():
	def nav(label):
		raw = {
			"kind": "footer", "variant": "columns", "brand": "Harbour",
			"columns": [
				{"title": "Pages", "links": [{"label": "Home", "href": "/"}]},
				{"title": "Contact", "links": [{"label": label, "href": "mailto:a@b.example"}]},
			],
		}  # fmt: skip
		ctx = Ctx()
		tree = REGISTRY["footer"].compile(REGISTRY["footer"].validate(raw, ctx), ctx)
		assert ctx.errors == []
		link = next(b for b in walk(tree) if b.get("innerHTML") == label)
		assert link["baseStyles"]["overflowWrap"] == "anywhere" and link["baseStyles"]["maxWidth"] == "100%"
		return next(b for b in walk(tree) if b["element"] == "nav")["mobileStyles"]["gridTemplateColumns"]

	assert nav("hello@cedarlane.example") == "minmax(0, 1fr)"
	assert nav("+971 4 555 0142") == "minmax(0, 1fr) minmax(0, 1fr)"
