"""Quality checks over a Builder tree."""

from huf.ai.deskai.quality.builder_checks import check_page
from huf.ai.deskai.tests.builder_section_samples import compiled, page

META = {"title": "Harbour Cycles", "description": "Bicycle repairs and rentals by the harbour."}


def block(element="div", text=None, children=(), **kw):
	return {
		"blockId": kw.pop("id", element),
		"element": element,
		"innerHTML": text,
		"children": list(children),
		**kw,
	}


def names(*sections, meta=META):
	return [f["check"] for f in check_page(page(*sections), meta=meta)]


def h1():
	return block("h1", "Hello there")


def test_a_compiled_page_is_clean():
	assert (
		names(
			*(
				compiled(k, v)[0]
				for k, v in (("nav", "bar"), ("hero", "split"), ("features", "bento"), ("footer", "columns"))
			)
		)
		== []
	)


def test_finding_shape():
	(found,) = check_page(page(), meta=META, route="books")
	assert set(found) == {"check", "severity", "where", "message", "fix"} and found["where"] == "books"


def test_h1_count_allows_one_per_record_state():
	found, missing = compiled("record_header", "plain")[0], compiled("not_found", "plain")[0]
	assert names(found, missing) == []
	assert names(h1(), found, missing) == ["h1_count"]
	assert names() == ["h1_count"]


def test_heading_order():
	assert names(h1(), block("h4", "Deep")) == ["heading_order"]


def test_meta():
	assert names(h1(), meta={}) == ["meta_title", "meta_description"]
	assert names(h1(), meta={"title": "x" * 80, "description": "y" * 200}) == [
		"meta_title",
		"meta_description",
	]


def test_images():
	assert names(h1(), block("img", attributes={"src": "/a.jpg"})) == ["image_alt"]
	assert names(h1(), block("img", attributes={"alt": "A"})) == ["image_source"]
	assert (
		names(
			h1(),
			block(
				"a",
				"Read",
				[block("img", attributes={"src": "/a.jpg", "alt": ""})],
				attributes={"href": "/a"},
			),
		)
		== []
	)


def test_links():
	assert names(h1(), block("a", "Go", attributes={"href": "#"})) == ["dead_link"]
	assert names(h1(), block("a", "Go", attributes={"href": "#faq"})) == ["dead_link"]
	assert names(h1(), block("p", 'See <a href="#">this</a>')) == ["dead_link"]
	assert (
		names(
			h1(),
			block("a", "Go", attributes={"href": "#faq"}),
			block("section", customAttributes={"id": "faq"}),
		)
		== []
	)


def test_copy():
	assert names(h1(), block("p", "Lorem ipsum dolor")) == ["placeholder_text"]
	assert names(h1(), block("p", "Unlock seamless growth")) == ["stock_phrase"]


def test_repeated_sections():
	twice = [compiled("cta", "band", id=name)[0] for name in ("one", "two")]
	assert names(h1(), *twice) == ["repeated_section"]
	assert names(h1(), twice[0], compiled("cta", "split")[0]) == []


def test_contrast():
	assert names(h1(), block("p", "Pale", baseStyles={"color": "#BBBBBB"})) == ["contrast"]
	assert names(h1(), block("p", "Big", baseStyles={"color": "#8A8A8A", "fontSize": "40px"})) == []


def test_widths():
	wide = {"width": "600px"}
	assert names(h1(), block(baseStyles=wide)) == ["fixed_width"]
	assert names(h1(), block(baseStyles=wide, mobileStyles={"width": "100%"})) == []
	assert names(h1(), block(baseStyles={"gridTemplateColumns": "repeat(3, 1fr)"})) == ["phone_columns"]
	assert (
		names(
			h1(),
			block(
				baseStyles={"gridTemplateColumns": "1fr 1fr 1fr"}, mobileStyles={"gridTemplateColumns": "1fr"}
			),
		)
		== []
	)


def test_merged_bands():
	one, two = compiled("quotes", "single", tone="ink")[0], compiled("cta", "split", tone="ink")[0]
	assert names(h1(), one, two) == ["merged_bands"]
	assert names(h1(), one, compiled("cta", "split")[0]) == []
