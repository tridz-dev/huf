"""Record sources added to a page that exists: never a live script change, never a rewritten hand-written script."""

# ruff: noqa: S101

import json

import pytest

from huf.ai.deskai.builder_authoring import service
from huf.ai.deskai.builder_authoring.data import blocks
from huf.ai.deskai.builder_authoring.errors import BuilderError, SpecError
from huf.ai.deskai.builder_authoring.store import drafts, provenance
from huf.ai.deskai.tests import builder_engine_fake as fakes
from huf.ai.deskai.tests.test_builder_engine_data import run

PAGE = "Builder Page"
HAND = 'records = ["mine"]\ndata.records = records\ndata.hours = "9 to 5"'
ADD = {"op": "insert_section", "section": {"kind": "collection", "id": "more"}, "source": fakes.SOURCE}


@pytest.fixture(autouse=True)
def site(monkeypatch):
	return fakes.install(monkeypatch)


def hand_built(site, **values):
	tree = [{"blockId": "root", "element": "div", "originalElement": "body", "children": [{"blockId": "habcd1", "element": "section"}]}]
	row = {"doctype": PAGE, "name": "page-hand", "page_title": "Ours", "route": "ours", "published": 0, "blocks": "[]"}
	row.update(draft_blocks=json.dumps(tree), creation=site.stamp(), modified=site.stamp(), page_data_script=HAND, **values)
	site.tables.setdefault(PAGE, {})["page-hand"] = row
	return row


def stored(site, page="page-hand"):
	return site.tables[PAGE][page]


def patch(page, *ops, **kw):
	return service.patch(page, service.read(page)["revision"], list(ops), **kw)


def test_draft_page_gets_the_block_after_its_own_script(site):
	hand_built(site)
	tried = patch("page-hand", ADD, dry_run=True)
	assert stored(site)["page_data_script"] == HAND
	out = patch("page-hand", ADD)
	script = stored(site)["page_data_script"]
	assert script.startswith(HAND + "\n# huf:begin huf_") and out["digest"] == tried["digest"]
	assert out["exposure"]["unknown"] and "hand-written" in out["exposure"]["text"] and "of Book" in out["exposure"]["text"]
	assert out["exposure"]["also"][0]["doctype"] == "Book" and not out["data_waits_for_publish"]
	name = next(iter(blocks.split(script)[1]))
	data = run(script, site)
	assert data["records"] == ["mine"] and data["hours"] == "9 to 5"
	assert data[name]["has_records"] and data[name]["records"][0]["url"] == "/books/B%201"
	assert f'"key": "{name}.records"' in json.dumps(json.loads(stored(site)["draft_blocks"]))
	assert service.read("page-hand")["provenance"] == "external"
	assert provenance.site_design() is None


@pytest.mark.parametrize("flag", ["published", "staging"])
def test_served_page_keeps_its_script_until_publish(site, flag):
	row = hand_built(site, **{flag: 1})
	row["blocks"], row["draft_blocks"] = row["draft_blocks"], None
	before = service.read("page-hand")["digest"]
	out = patch("page-hand", ADD)
	assert stored(site)["page_data_script"] == HAND and out["data_waits_for_publish"]
	seen = service.read("page-hand")
	assert seen["digest"] == out["digest"] != before and "store.preview.page" in seen["preview_url"]
	review = service.publish_review("page-hand", out["revision"])
	assert review["digest"] == out["digest"] and review["exposure"]["also"][0]["filter"] == {"published": ["=", 1]}
	live = service.publish("page-hand", out["revision"], review["digest"])
	assert stored(site)["page_data_script"].count("# huf:begin") == 1 and live["digest"] == review["digest"]
	assert provenance.recall("page-hand")["pending"] is None
	seen = service.read("page-hand")
	assert seen["digest"] == live["digest"] and "store.preview.page" in seen["preview_url"]
	# taking the section away also takes its query away, again only at publish
	out = patch("page-hand", {"op": "remove_section", "block": "more"})
	assert "# huf:begin" in stored(site)["page_data_script"]
	review = service.publish_review("page-hand", out["revision"])
	service.publish("page-hand", out["revision"], review["digest"])
	assert stored(site)["page_data_script"].rstrip("\n") == HAND
	assert not provenance.recall("page-hand")["sources"]


def test_a_live_script_edit_after_the_review_voids_it(site):
	hand_built(site, published=1)
	out = patch("page-hand", ADD)
	review = service.publish_review("page-hand", out["revision"])
	stored(site)["page_data_script"] = HAND + "\ndata.more = 1"
	with pytest.raises(BuilderError) as caught:
		service.publish("page-hand", out["revision"], review["digest"])
	assert caught.value.code == "stale_digest"
	doc = site.get_doc(PAGE, "page-hand")
	assert "data.more = 1\n# huf:begin" in drafts.script_of(doc)


def test_an_edited_block_is_reported_as_unknown(site):
	hand_built(site)
	patch("page-hand", ADD)
	row = stored(site)
	row["page_data_script"] = row["page_data_script"].replace("['published', '=', 1]", "")
	shown = service.publish_review("page-hand", service.read("page-hand")["revision"])["exposure"]
	assert shown["unknown"] and "also" not in shown


@pytest.mark.parametrize("script", ["data.x = (", "frappe = 1", "data = {}", "def data():\n\tpass", 'x = """open'])
def test_scripts_that_cannot_be_extended_are_refused(site, script):
	hand_built(site)["page_data_script"] = script
	with pytest.raises(BuilderError) as caught:
		patch("page-hand", ADD)
	assert caught.value.code == "unsafe_data_script" and stored(site)["page_data_script"] == script


def test_huf_page_takes_a_second_source_and_shares_equal_ones(site):
	made = service.create(fakes.listing())
	sold = {**fakes.SOURCE, "public_filter": {"status": "Listed"}}
	twin = {**ADD, "section": {"kind": "collection", "id": "again"}, "source": sold}
	out = patch(made["page"], {**ADD, "source": sold}, twin)
	script = stored(site, made["page"])["page_data_script"]
	assert script.count("# huf:begin") == 1 and out["exposure"]["doctype"] == "Book" and len(out["exposure"]["also"]) == 1
	seen = service.read(made["page"])
	assert seen["provenance"] == "huf" and seen["digest"] == out["digest"]
	# a replaced section keeps the source it had
	patch(made["page"], {"op": "replace_section", "block": "again", "section": {"kind": "collection", "heading": "Now"}})
	assert stored(site, made["page"])["page_data_script"] == script


def test_count_is_one_key_and_counts_past_the_limit(site):
	site.add_rows("Book", [{"name": f"C{i}", "title": "x", "published": 1} for i in range(1300)])
	section = {"kind": "collection", "count_label": "books & more"}
	made = service.create(fakes.listing(content=None, sections=[{"kind": "hero"}, section]))
	data = run(stored(site, made["page"])["page_data_script"], site)
	assert (data["count_text"], data["record_count"], len(data["records"])) == ("1,301 books &amp; more", 1301, 24)
	out = patch(made["page"], {"op": "insert_section", "section": {"kind": "cta", "count_label": "in stock"}})
	script = stored(site, made["page"])["page_data_script"]
	name = next(iter(blocks.split(script)[1]))
	assert run(script, site)[name]["count_text"] == "1,301 in stock"
	assert "also" not in out["exposure"]
	with pytest.raises(SpecError, match="A count needs a source"):
		service.create({"route": "z", "title": "Z", "sections": [{"kind": "hero", "count_label": "x"}]})


def test_too_many_sources(site):
	hand_built(site)
	ops = [{**ADD, "section": {"kind": "collection", "id": f"s{i}"}, "source": {**fakes.SOURCE, "limit": i + 1}} for i in range(7)]
	with pytest.raises(BuilderError) as caught:
		patch("page-hand", *ops)
	assert caught.value.code == "too_many_sources"


OTHER = {**ADD, "section": {"kind": "collection", "id": "other"}, "source": {**fakes.SOURCE, "public_filter": {"status": "Listed"}}}
WIDE, NARROW = "['published', '=', 1]", "['published', '=', 1], ['status', '=', 'Listed']"


def go_live(page):
	revision = service.read(page)["revision"]
	review = service.publish_review(page, revision)
	return service.publish(page, revision, review["digest"])


def test_a_hand_edited_block_survives_the_next_source_and_publish(site):
	hand_built(site)
	patch("page-hand", ADD)
	go_live("page-hand")
	row = stored(site)
	row["page_data_script"] = row["page_data_script"].replace(WIDE, NARROW)
	assert NARROW in row["page_data_script"]
	out = patch("page-hand", OTHER)
	review = service.publish_review("page-hand", out["revision"])
	assert review["digest"] == out["digest"] and review["exposure"]["unknown"]
	go_live("page-hand")
	script = stored(site)["page_data_script"]
	assert NARROW in script and script.count("# huf:begin") == 2


def test_a_block_edited_or_deleted_while_a_publish_waits_is_not_restored(site):
	hand_built(site)
	patch("page-hand", ADD)
	go_live("page-hand")
	patch("page-hand", OTHER)
	row = stored(site)
	row["page_data_script"] = row["page_data_script"].replace(WIDE, NARROW)
	assert NARROW in drafts.script_of(site.get_doc(PAGE, "page-hand"))
	row["page_data_script"] = HAND
	assert drafts.script_of(site.get_doc(PAGE, "page-hand")).count("# huf:begin") == 1


def test_an_edited_block_is_not_replaced_by_adding_its_source_again(site):
	hand_built(site)
	patch("page-hand", ADD)
	row = stored(site)
	row["page_data_script"] = edited = row["page_data_script"].replace(WIDE, NARROW)
	with pytest.raises(BuilderError) as caught:
		patch("page-hand", {**ADD, "section": {"kind": "collection", "id": "twin"}})
	assert caught.value.code == "edited_source" and stored(site)["page_data_script"] == edited


def test_a_duplicate_of_a_page_with_a_source_can_take_another(site):
	hand_built(site)
	patch("page-hand", ADD)
	copy = {**stored(site), "name": "page-copy", "route": "copy", "creation": site.stamp(), "modified": site.stamp()}
	site.tables[PAGE]["page-copy"] = copy
	go_live("page-copy")
	out = patch("page-copy", OTHER)
	assert service.read("page-copy")["digest"] == out["digest"]
	go_live("page-copy")
	assert stored(site, "page-copy")["page_data_script"].count("# huf:begin") == 2


def test_new_pages_follow_live_or_own_pages_and_not_the_last_edited_draft(site):
	def make(route, brand, **values):
		made = service.create(fakes.listing(route=route, content={"brand": brand}))
		stored(site, made["page"]).update(is_template=0, owner="other@example.com", **values)
		return made["page"]

	brand = lambda: provenance.site_memory().get("brand")  # noqa: E731
	make("a", "Foreign")
	assert provenance.site_memory() == {"design": None}
	live = make("b", "Live", published=1)
	mine = make("c", "Mine")
	stored(site, mine)["owner"] = site.session.user
	make("d", "Foreign")
	assert brand() == "Mine"
	patch(live, {"op": "remove_section", "block": "footer"})
	assert brand() == "Mine", "an edit does not make a page the newest"
	stored(site, mine)["owner"] = "other@example.com"
	assert brand() == "Live"
