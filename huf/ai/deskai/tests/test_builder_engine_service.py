"""Service functions against an in-memory site: permissions, partial writes, stale edits, live pages, publishing."""

# ruff: noqa: S101

import copy
import json
from types import SimpleNamespace

import pytest

from huf.ai.deskai.builder_authoring import patch as patching
from huf.ai.deskai.builder_authoring import read as reading
from huf.ai.deskai.builder_authoring import service
from huf.ai.deskai.builder_authoring.errors import BuilderError, SpecError
from huf.ai.deskai.builder_authoring.store import drafts, provenance
from huf.ai.deskai.tests import builder_engine_fake as fakes

PAGE = "Builder Page"


@pytest.fixture(autouse=True)
def site(monkeypatch):
	return fakes.install(monkeypatch)


def refused(code, call, *args, **kw):
	with pytest.raises(BuilderError) as caught:
		call(*args, **kw)
	assert caught.value.code == code


def rows(site, doctype=PAGE):
	return list(site.tables.get(doctype, {}).values())


def test_create_makes_one_unpublished_draft(site):
	checked = service.validate(fakes.listing())
	assert checked["ok"] and not site.writes
	made = service.create(fakes.listing())
	page = site.tables[PAGE][made["page"]]
	assert (page["published"], page["blocks"], page["route"]) == (0, "[]", "books")
	assert json.loads(page["draft_blocks"])[0]["originalElement"] == "body"
	assert "frappe.db.get_all" in page["page_data_script"]
	assert made["digest"] == checked["digest"] and made["published"] is False
	assert made["preview_url"].endswith(made["page"]) and made["editor_url"] == f"/builder/page/{made['page']}"
	assert made["exposure"]["doctype"] == "Book"
	assert [f["check"] for f in made["findings"]] == ["no_detail_page"]
	assert ("insert", PAGE, False) in site.writes and ("insert", PAGE, True) not in site.writes
	seen = service.read(made["page"])
	assert (seen["revision"], seen["digest"], seen["provenance"], seen["has_draft"]) == (made["revision"], made["digest"], "huf", True)


def test_nothing_is_written_when_anything_is_wrong(site):
	checked = service.validate(fakes.listing(route="Bad Route"))
	assert not checked["ok"] and checked["errors"][0]["path"] == "route" and checked["digest"] is None
	with pytest.raises(SpecError):
		service.create(fakes.listing(route="Bad Route"))
	site.denied.add((PAGE, "create"))
	refused("not_permitted", service.create, fakes.listing())
	site.denied.clear()
	site.apps = ["frappe"]
	refused("builder_missing", service.create, fakes.listing())
	assert not site.writes and not rows(site)


def test_a_failure_after_the_insert_leaves_no_row(site, monkeypatch):
	site.tamper = lambda values: values.update(published=1)
	refused("not_saved_as_reviewed", service.create, fakes.listing())
	assert not rows(site)
	site.tamper = None

	def broken(record):
		raise RuntimeError

	monkeypatch.setattr(provenance, "remember", broken)
	with pytest.raises(RuntimeError):
		service.create(fakes.listing())
	assert not rows(site)


def test_new_pages_follow_the_site(site):
	content = {"brand": "Library", "links": [{"label": "Books", "href": "/books"}]}
	service.create(fakes.listing(design={"palette": "forest"}, content=content))
	made = service.create(fakes.detail(content={}))
	record = provenance.recall(made["page"])
	assert record["plan"]["design"]["palette"] == "forest"
	assert service.inspect()["design"]["palette"] == "forest"
	tree = drafts.tree_of(site.get_doc(PAGE, made["page"]))
	assert "Library" in reading.outline(tree)
	assert "no_detail_page" not in {f["check"] for f in service.validate(fakes.listing(route="more"))["findings"]}


def test_provenance_tells_huf_from_hand_edits(site):
	page = service.create(fakes.listing())["page"]
	tree = drafts.tree_of(site.get_doc(PAGE, page))
	assert provenance.state(provenance.recall(page), tree) == "huf"
	tree[0]["baseStyles"]["color"] = "red"
	site.tables[PAGE][page]["draft_blocks"] = json.dumps(tree)
	assert service.read(page)["provenance"] == "customized"
	site.tables[PAGE][page]["creation"] = "2020-01-01"
	assert provenance.recall(page) is None and service.read(page)["provenance"] == "external"
	provenance.on_builder_page_trash(SimpleNamespace(name=page))
	assert not rows(site, provenance.SPEC_DOCTYPE)


def headings(page):
	return {line.split()[0]: line for line in service.read(page)["outline"].splitlines()}


def section_ids(site, page):
	return [s["customAttributes"]["id"] for s in drafts.tree_of(site.get_doc(PAGE, page))[0]["children"]]


def test_outline_is_small_and_addressable(site):
	made = service.create(fakes.listing())
	text = service.read(made["page"])["outline"]
	assert len(text.encode()) <= reading.BUDGET and "[collection:plain #collection]" in text and "title" in text
	tree = drafts.tree_of(site.get_doc(PAGE, made["page"]))
	for ref in headings(made["page"]):
		assert reading.find(tree, ref)[0]
	big = copy.deepcopy(tree)
	one = big[0]["children"][0]
	for i in range(300):
		extra = json.loads(json.dumps(one).replace('"blockId": "h', f'"blockId": "z{i}x'))
		big[0]["children"].append(extra)
	assert len(reading.outline(big).encode()) <= reading.BUDGET
	detail = service.read(made["page"], "collection")["block"]
	assert detail["element"] == "section" and "repeats records" in detail["inside"]
	refused("unknown_block", service.read, made["page"], "zzzz")
	refused("unknown_page", service.read, "page-x")
	assert reading.outline([]) == "(empty page)"


def test_patch_applies_all_operations(site):
	made = service.create(fakes.listing())
	tree = drafts.tree_of(site.get_doc(PAGE, made["page"]))
	title = tree[0]["children"][1]["children"][0]["blockId"]
	link = tree[0]["children"][1]["children"][1]["children"][0]["blockId"]
	out = service.patch(
		made["page"],
		made["revision"],
		[
			{"op": "set_text", "block": title[:7], "text": "Books & more"},
			{"op": "set_style", "block": title, "style": {"fontSize": "40px", "color": None}, "device": "mobile"},
			{"op": "set_attr", "block": link, "name": "href", "value": "/visit"},
			{"op": "insert_section", "section": {"kind": "faq", "heading": "Questions"}},
			{"op": "move_section", "block": "faq", "after": "nav"},
			{"op": "replace_section", "block": "page-header", "section": {"kind": "page_header", "heading": "New"}},
		],
	)
	assert len(out["diff"]) == 6 and out["revision"] != made["revision"]
	assert section_ids(site, made["page"]) == ["nav", "faq", "page-header", "collection", "footer"]
	seen = service.read(made["page"])
	assert (seen["digest"], seen["revision"], seen["provenance"]) == (out["digest"], out["revision"], "huf")
	out = service.patch(made["page"], out["revision"], [{"op": "remove_section", "block": "faq"}])
	assert "faq" not in section_ids(site, made["page"])


def test_patch_is_atomic_and_reports_everything(site):
	made = service.create(fakes.listing())
	before = copy.deepcopy(site.tables)
	tree = drafts.tree_of(site.get_doc(PAGE, made["page"]))
	collection = tree[0]["children"][2]
	card = collection["children"][1]["children"][0]["children"][0]["blockId"]
	title = collection["children"][0]["blockId"]
	bad = [
		{"op": "set_text", "block": title, "text": "fine"},
		{"op": "set_text", "block": title, "text": "{{ x }}"},
		{"op": "set_text", "block": card, "text": "bound"},
		{"op": "set_text", "block": "collection", "text": "container"},
		{"op": "set_txt", "block": title, "text": "x"},
		{"op": "set_text", "block": "nope", "text": "x"},
		{"op": "set_text", "block": title},
		{"op": "set_style", "block": title, "style": {"font-size": "2px", "padding": "1px", "width": "100", "color": "red;}", "backgroundImage": "url(x)"}},
		{"op": "set_attr", "block": title, "name": "onclick", "value": "x"},
		{"op": "set_attr", "block": title, "name": "href", "value": "/x"},
		{"op": "set_attr", "block": card, "name": "href", "value": "/x"},
		{"op": "set_attr", "block": card, "name": "href", "value": "javascript:x"},
		{"op": "insert_section", "section": {"kind": "faq", "id": "nav"}},
		{"op": "insert_section", "section": {"kind": "record_header"}},
		{"op": "move_section", "block": title, "after": "nav"},
		{"op": "insert_section", "section": {"kind": "faq", "heading": "<b>x</b>"}},
	]
	with pytest.raises(SpecError) as caught:
		service.patch(made["page"], made["revision"], bad)
	found = {e["path"]: e for e in caught.value.errors}
	assert {path.split(".")[0] for path in found} == {f"ops[{i}]" for i in range(1, len(bad))}
	assert found["ops[4].op"]["fix"] == "Use 'set_text'."
	assert found["ops[7].style.font-size"]["fix"] == "Use 'fontSize'." and found["ops[7].style.width"]["fix"] == "Use '100px'."
	assert {f"ops[7].style.{p}" for p in ("padding", "color", "backgroundImage")} <= set(found)
	assert collection["blockId"] in found["ops[14].block"]["fix"]
	assert site.tables == before


def test_patch_limits_and_last_section(site):
	made = service.create({"route": "a", "title": "A", "sections": [{"kind": "hero"}]})
	for ops in ([], None, [{"op": "set_text"}] * 21):
		with pytest.raises(SpecError):
			service.patch(made["page"], made["revision"], ops)
	with pytest.raises(SpecError, match="at least one section"):
		service.patch(made["page"], made["revision"], [{"op": "remove_section", "block": "hero"}])


def test_dry_run_writes_nothing(site):
	made = service.create(fakes.listing())
	before = copy.deepcopy(site.tables)
	op = [{"op": "remove_section", "block": "page-header"}]
	tried = service.patch(made["page"], made["revision"], op, dry_run=True)
	assert site.tables == before and tried["revision"] == made["revision"] and tried["dry_run"]
	assert service.patch(made["page"], made["revision"], op)["digest"] == tried["digest"]


def test_stale_and_forbidden_patches(site):
	made = service.create(fakes.listing())
	op = [{"op": "remove_section", "block": "page-header"}]
	service.patch(made["page"], made["revision"], op)
	refused("stale_revision", service.patch, made["page"], made["revision"], op)
	refused("stale_revision", service.patch, made["page"], None, op)
	now = service.read(made["page"])["revision"]
	site.denied.add((PAGE, "write"))
	refused("not_permitted", service.patch, made["page"], now, op)
	site.denied.clear()
	site.tables[PAGE][made["page"]]["is_standard"] = 1
	refused("locked_page", service.patch, made["page"], now, op)
	site.denied.add((PAGE, "read"))
	refused("not_permitted", service.read, made["page"])


def go_live(site, spec=None):
	made = service.create(spec or fakes.listing())
	review = service.publish_review(made["page"], made["revision"])
	return review, service.publish(made["page"], made["revision"], review["digest"])


def test_patching_a_live_page_touches_only_its_draft(site):
	_, live = go_live(site)
	before = dict(site.tables[PAGE][live["page"]])
	out = service.patch(live["page"], live["revision"], [{"op": "remove_section", "block": "page-header"}])
	after = site.tables[PAGE][live["page"]]
	assert {k for k in after if after[k] != before.get(k)} == {"draft_blocks", "modified"}
	assert out["published"] and service.read(live["page"])["has_draft"]
	site.tamper = lambda values: values.update(blocks=values["draft_blocks"])
	refused("not_saved_as_reviewed", service.patch, live["page"], out["revision"], [{"op": "remove_section", "block": "footer"}])
	assert site.tables[PAGE][live["page"]]["blocks"] == before["blocks"]


def test_bound_sections_need_the_generated_script(site):
	made = service.create(fakes.listing())
	op = [{"op": "replace_section", "block": "collection", "section": {"kind": "collection"}}]
	assert service.patch(made["page"], made["revision"], op, dry_run=True)["diff"]
	site.tables[PAGE][made["page"]]["page_data_script"] = "data.records = []"
	with pytest.raises(SpecError, match="needs a source of records"):
		service.patch(made["page"], made["revision"], op)


def test_an_added_section_needs_its_own_valid_source(site):
	made = service.create({"route": "a", "title": "A", "sections": [{"kind": "hero"}]})
	cases = (
		({"section": {"kind": "collection"}}, "needs_source", "ops[0].section"),
		({"section": {"kind": "faq", "source": fakes.SOURCE}}, "misplaced_source", "ops[0].section.source"),
		({"section": {"kind": "faq"}, "source": fakes.SOURCE}, "unused_source", "ops[0].source"),
		({"section": {"kind": "record_header"}, "source": fakes.detail()["source"]}, "route_variable", "ops[0].source"),
		({"section": {"kind": "collection"}, "source": {**fakes.SOURCE, "limit": 0}}, "out_of_range", "ops[0].source.limit"),
	)
	for op, code, path in cases:
		with pytest.raises(SpecError) as caught:
			service.patch(made["page"], made["revision"], [{"op": "insert_section", **op}])
		assert [(e["code"], e["path"]) for e in caught.value.errors] == [(code, path)]


def test_shared_scripts_and_components_are_part_of_the_review(site):
	made = service.create(fakes.listing())
	page = site.tables[PAGE][made["page"]]
	tree = json.loads(page["draft_blocks"])
	tree[0]["children"][0]["extendedFromComponent"] = "outer"
	page["draft_blocks"] = json.dumps(tree)
	inner = {"name": "inner", "block": json.dumps({"blockId": "i"})}
	site.add_rows("Builder Component", [{"name": "outer", "block": json.dumps({"children": [{"extendedFromComponent": "inner"}]})}, inner])
	first = service.publish_review(made["page"], made["revision"])
	assert not first["custom_code"]
	site.tables["Builder Component"]["inner"]["block"] = json.dumps({"clientScript": {"js": "x()"}})
	second = service.publish_review(made["page"], made["revision"])
	assert second["custom_code"] and second["digest"] != first["digest"]


def test_publish_is_bound_to_the_review(site):
	review, live = go_live(site)
	assert review["exposure"]["fields"] and review["guest_visible"] and not review["becomes_home"]
	assert live["published"] and live["url"] == "https://site.test/books" and live["digest"] == review["digest"]
	refused("nothing_to_publish", service.publish_review, live["page"], live["revision"])

	made = service.create(fakes.detail())
	review = service.publish_review(made["page"], made["revision"])
	refused("stale_digest", service.publish, made["page"], made["revision"], "0" * 64)
	changed = site.tables[PAGE][made["page"]]
	for field, value in (("page_data_script", "x"), ("head_html", "<script>"), ("route", "other/:book"), ("page_title", "Other")):
		old, changed[field] = changed.get(field), value
		refused("stale_digest", service.publish, made["page"], made["revision"], review["digest"])
		changed[field] = old
	service.patch(made["page"], made["revision"], [{"op": "remove_section", "block": "not-found"}])
	refused("stale_revision", service.publish, made["page"], made["revision"], review["digest"])
	assert not site.tables[PAGE][made["page"]]["published"]


def test_publish_review_warns_about_what_huf_cannot_see(site):
	made = service.create(fakes.listing())
	page = site.tables[PAGE][made["page"]]
	page.update(page_data_script="data.x = 1", head_html="<script></script>", authenticated_access=1)
	review = service.publish_review(made["page"], made["revision"])
	assert review["exposure"]["unknown"] and review["custom_code"] and not review["guest_visible"]


def test_route_taken_after_the_draft_blocks_publishing(site):
	made = service.create(fakes.listing())
	site.add_rows("Web Page", [{"name": "w", "route": "books"}])
	with pytest.raises(SpecError, match="already uses /books"):
		service.publish_review(made["page"], made["revision"])


def home(site, route=None):
	settings = site.tables["Builder Settings"]["Builder Settings"]
	if route is not None:
		settings["home_page"] = route
	return settings.get("home_page")


def test_the_first_published_page_does_not_take_the_root_or_change_other_reviews(site):
	first, second = service.create(fakes.listing()), service.create(fakes.listing(route="other"))
	reviews = [service.publish_review(made["page"], made["revision"]) for made in (first, second)]
	assert [r["becomes_home"] for r in reviews] == [False, False]
	live = service.publish(first["page"], first["revision"], reviews[0]["digest"])
	assert live["published"] and live["home"] is False and not home(site)
	assert service.publish_review(second["page"], second["revision"]) == reviews[1]


def test_home_is_set_only_when_asked_for_draft_and_live_pages(site):
	made, other = service.create(fakes.listing()), service.create(fakes.listing(route="other"))
	review = service.publish_review(made["page"], made["revision"], home=True)
	assert (review["becomes_home"], review["replaces_home"]) == (True, None)
	live = service.publish(made["page"], made["revision"], review["digest"], home=True)
	assert live["home"] and home(site) == "books"
	refused("nothing_to_publish", service.publish_review, live["page"], live["revision"], home=True)

	review = service.publish_review(other["page"], other["revision"])
	other = service.publish(other["page"], other["revision"], review["digest"])
	assert other["home"] is False and home(site) == "books"
	refused("nothing_to_publish", service.publish_review, other["page"], other["revision"])
	review = service.publish_review(other["page"], other["revision"], home=True)
	assert (review["becomes_home"], review["replaces_home"], review["replaces_live"]) == (True, "books", False)
	assert service.publish(other["page"], other["revision"], review["digest"], home=True)["revision"] == other["revision"]
	assert home(site) == "other" and service.inspect()["home_page"] == "other"


def test_home_needs_the_settings_permission_and_an_open_fixed_page(site):
	made, detail = service.create(fakes.listing()), service.create(fakes.detail())
	digest = service.publish_review(made["page"], made["revision"])["digest"]
	refused("not_a_home_page", service.publish_review, detail["page"], detail["revision"], home=True)
	site.denied.add(("Builder Settings", "write"))
	refused("not_permitted", service.publish_review, made["page"], made["revision"], home=True)
	refused("not_permitted", service.publish, made["page"], made["revision"], digest, home=True)
	assert not home(site) and not site.tables[PAGE][made["page"]]["published"]
	site.denied.clear()
	site.tables[PAGE][made["page"]]["authenticated_access"] = 1
	refused("not_a_home_page", service.publish_review, made["page"], made["revision"], home=True)


def test_a_page_whose_address_is_already_the_home_page_says_so(site):
	made = service.create(fakes.listing())
	home(site, "books")
	review = service.publish_review(made["page"], made["revision"])
	assert (review["becomes_home"], review["replaces_home"]) == (True, None)


def test_check_renders_with_a_public_record(site):
	made = service.create(fakes.detail())
	seen = {}

	def render(route_variables=None):
		seen.update(route_variables)
		site.local.form_dict = {"left": "behind"}
		return '<body><h1 class="a">T</h1>' + '<section data-section="x">' * 9 + "</body>"

	site.tables[PAGE][made["page"]]["get_preview_html"] = render
	out = service.check(made["page"])
	assert seen == {"book": "B 1"} and out["rendered"]["ok"] and out["rendered"]["h1"] == 1
	assert "lint" not in out and site.local.form_dict == {}
	site.attrs["builder.lint.lint_page"] = lambda page: {"errors": []}
	assert service.check(made["page"])["lint"] == {"errors": []}

	def fails(route_variables=None):
		raise RuntimeError

	site.tables[PAGE][made["page"]]["get_preview_html"] = fails
	assert service.check(made["page"])["rendered"]["error"] == "RuntimeError"


def test_inspect(site):
	service.create(fakes.listing())
	out = service.inspect(doctypes=["Book", "User"])
	assert out["doctypes"][0]["publish_fields"] == ["published", "status"]
	assert out["doctypes"][1]["error"]["code"] == "unknown_doctype"
	assert out["pages"][0]["route"] == "books"
	assert "Book" in service.inspect("boo")["doctypes"]


def test_patch_never_changes_the_given_tree(site):
	made = service.create(fakes.listing())
	tree = drafts.tree_of(site.get_doc(PAGE, made["page"]))
	before = copy.deepcopy(tree)
	after, diff, _ = patching.apply(tree, [{"op": "remove_section", "block": "nav"}], page_key="books", look=fakes.Look())
	assert tree == before and after != before and diff[0]["what"] == "section removed"
