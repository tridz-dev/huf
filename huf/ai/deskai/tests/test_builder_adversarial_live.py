"""Edits, publishing and permissions of stored Builder pages under hostile or stale callers."""

# ruff: noqa: S101

from __future__ import annotations

import copy
import json

import frappe
import pytest

service = pytest.importorskip("huf.ai.deskai.builder_authoring.service")

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.tests.test_builder_adversarial_env import READER, site, unchanged
from huf.ai.deskai.tests.test_builder_adversarial_scan import as_tree, tree_problems, walk
from huf.ai.deskai.tests.test_builder_adversarial_spec import (
	PAYLOADS,
	URLS,
	detail,
	listing,
	simple,
)

LIVE_FIELDS = ("blocks", "page_data_script", "route", "page_title", "meta_description", "published", "head_html",
	"body_html", "client_scripts", "dynamic_route", "authenticated_access", "disable_indexing", "canonical_url")  # fmt: skip


def draft(site, spec=None):  # noqa: F811
	made = service.create(copy.deepcopy(spec or listing()))
	site.writes.clear()
	return made["page"], made["revision"]


def live(site, spec=None):  # noqa: F811
	page, revision = draft(site, spec)
	seen = service.read(page)
	service.publish(page, revision, seen["digest"])
	site.writes.clear()
	return page, service.read(page)["revision"]


def blocks_of(page):
	doc = frappe.get_doc("Builder Page", page)
	return as_tree(doc.draft_blocks or doc.blocks)


def text_block(page):
	return next(
		b["blockId"]
		for b in walk(blocks_of(page))
		if b.get("innerHTML") and "data" not in str(b.get("dataKey"))
	)


def section_ids(page):
	tree = blocks_of(page)
	return [b["blockId"] for b in (tree[0] if isinstance(tree, list) else tree)["children"]]


def refuses(site, call, *args, **kw):  # noqa: F811
	with unchanged(site), pytest.raises(ContractError) as caught:
		call(*args, **kw)
	return caught.value


# ------------------------------------------------------------------ patch: content
@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS)
def test_patched_text_is_refused_or_inert(site, payload):  # noqa: F811
	page, revision = draft(site)
	try:
		service.patch(page, revision, [{"op": "set_text", "block": text_block(page), "text": payload}])
	except ContractError:
		assert site.writes == []
	assert tree_problems(blocks_of(page)) == []


@pytest.mark.parametrize("value", URLS)
def test_patched_links_are_refused(site, value):  # noqa: F811
	page, revision = draft(site)
	for name in ("href", "src", "HREF", "xlink:href", "srcset", "poster"):
		refuses(
			site,
			service.patch,
			page,
			revision,
			[{"op": "set_attr", "block": text_block(page), "name": name, "value": value}],
		)


@pytest.mark.parametrize(
	"name",
	[
		"onclick",
		"ONLOAD",
		"on click",
		"style",
		"srcdoc",
		"formaction",
		"x onload",
		'a"b',
		"",
		"http-equiv",
		"class",
		"data-x{{1}}",
		None,
		5,
	],
)
def test_patched_attribute_names_are_allowlisted(site, name):  # noqa: F811
	page, revision = draft(site)
	refuses(
		site,
		service.patch,
		page,
		revision,
		[{"op": "set_attr", "block": text_block(page), "name": name, "value": "x"}],
	)


@pytest.mark.parametrize(("name", "value"), [
	("color", "red;}</style><script>"), ("backgroundImage", "url(javascript:alert(1))"), ("backgroundImage", "url(//evil.example/x)"),
	("color", "{{ x }}"), ("width", "expression(alert(1))"), ("behavior", "url(x.htc)"), ("color:red;x", "1"), ("content", '"\\"}body{display:none'),
	("color", "var(--x"), ("color", {"a": 1}), ("color", "x" * 100_000),
])  # fmt: skip
def test_patched_styles_are_refused(site, name, value):  # noqa: F811
	page, revision = draft(site)
	block = text_block(page)
	for device in ("desktop", "mobile", "hover", None):
		op = {"op": "set_style", "block": block, "style": {name: value}, "device": device}
		refuses(site, service.patch, page, revision, [op])


# ------------------------------------------------------------------ patch: addressing and shape
@pytest.mark.parametrize("block", ["", "h", None, 5, ["x"], "zz", "h%", "*", "root"])
def test_blocks_are_addressed_by_one_id_or_a_unique_prefix(site, block):  # noqa: F811
	page, revision = draft(site)
	refuses(site, service.patch, page, revision, [{"op": "set_text", "block": block, "text": "x"}])


def test_ambiguous_prefix_and_exact_match(site):  # noqa: F811
	page, _revision = draft(site)
	doc = frappe.get_doc("Builder Page", page)
	tree = as_tree(doc.draft_blocks)
	texts = [b for b in walk(tree) if b.get("innerHTML") and not b.get("dataKey")][:2]
	for block, new in zip(texts, ("habcdef001", "habcdef0012"), strict=True):
		block["blockId"] = new
	doc.draft_blocks = json.dumps(tree)
	doc.save()
	revision = service.read(page)["revision"]
	refuses(site, service.patch, page, revision, [{"op": "set_text", "block": "habcdef", "text": "x"}])
	service.patch(page, revision, [{"op": "set_text", "block": "habcdef001", "text": "Exact"}])
	changed = {b["blockId"]: b.get("innerHTML") for b in walk(blocks_of(page))}
	assert "Exact" in changed["habcdef001"] and "Exact" not in changed["habcdef0012"]


@pytest.mark.parametrize("ops", [
	None, [], {}, "x", [None], [{}], [{"op": "eval"}], [{"op": ["set_text"]}], [{"op": "set_text"}], [{"op": "set_data_script", "text": "x"}],
	[{"op": "set_filter", "filters": {}}], [{"op": "remove_section"}], [{"op": "remove_section", "block": "nope"}],
	[{"op": "insert_section", "section": {"kind": "raw_html", "html": "x"}}], [{"op": "insert_section", "section": "x"}],
	[{"op": "insert_section", "after": "nope", "section": {"kind": "statement", "text": "x"}}],
], ids=lambda v: None)  # fmt: skip
def test_malformed_ops_are_refused(site, ops):  # noqa: F811
	page, revision = draft(site)
	refuses(site, service.patch, page, revision, ops)


def test_op_flood_and_growth(site):  # noqa: F811
	page, revision = draft(site)
	op = {"op": "set_text", "block": text_block(page), "text": "x"}
	refuses(site, service.patch, page, revision, [op] * 21)
	refuses(site, service.patch, page, revision, [{**op, "text": "x" * 1_000_000}])


def test_one_bad_op_cancels_the_whole_patch(site):  # noqa: F811
	page, revision = draft(site)
	good = {"op": "set_text", "block": text_block(page), "text": "changed"}
	refuses(site, service.patch, page, revision, [good, {"op": "set_text", "block": "nope", "text": "x"}])


def test_sections_cannot_move_after_themselves_or_vanish_entirely(site):  # noqa: F811
	page, revision = draft(site)
	first = section_ids(page)[0]
	try:
		service.patch(page, revision, [{"op": "move_section", "block": first, "after": first}])
	except ContractError:
		pass
	assert first in section_ids(page)
	revision = service.read(page)["revision"]
	refuses(
		site, service.patch, page, revision, [{"op": "remove_section", "block": s} for s in section_ids(page)]
	)


def test_dry_run_writes_nothing_and_predicts_the_digest(site):  # noqa: F811
	page, revision = draft(site)
	ops = [{"op": "set_text", "block": text_block(page), "text": "Predicted"}]
	with unchanged(site):
		plan = service.patch(page, revision, ops, dry_run=True)
	assert site.writes == [] and plan["diff"]
	assert service.patch(page, revision, ops)["digest"] == plan["digest"]


# ------------------------------------------------------------------ stale callers
@pytest.mark.parametrize("revision", ["", None, "2020-01-01 00:00:00", 0, True, "latest"])
def test_wrong_revision_is_refused(site, revision):  # noqa: F811
	page, _ = draft(site)
	refuses(site, service.patch, page, revision, [{"op": "set_text", "block": text_block(page), "text": "x"}])
	refuses(site, service.publish, page, revision, service.read(page)["digest"])


def test_second_editor_loses_with_a_code(site):  # noqa: F811
	page, revision = draft(site)
	ops = [{"op": "set_text", "block": text_block(page), "text": "one"}]
	service.patch(page, revision, ops)
	assert getattr(refuses(site, service.patch, page, revision, ops), "code", None) == "stale_revision"


# ------------------------------------------------------------------ live pages
def test_patching_a_live_page_touches_only_the_draft(site):  # noqa: F811
	page, revision = live(site)
	before = dict(site.tables["Builder Page"][page])
	for op in (
		{"op": "set_text", "block": text_block(page), "text": "Draft only"},
		{"op": "insert_section", "section": {"kind": "statement", "id": "extra", "text": "New"}},
	):
		revision = service.patch(page, revision, [op])["revision"]
	after = site.tables["Builder Page"][page]
	changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
	assert changed <= {"draft_blocks", "modified", "modified_by"}, changed
	assert {w[2] for w in site.writes if w[1] == "Builder Page"} <= {page}
	assert "Draft only" not in json.dumps(as_tree(after["blocks"]))


def test_live_page_cannot_gain_data_through_a_section(site):  # noqa: F811
	page, revision = live(site)
	section = {
		"kind": "collection",
		"id": "more",
		"source": {"doctype": "Book", "fields": {"title": "title"}, "all_public": True},
	}
	before = dict(site.tables["Builder Page"][page])
	try:
		service.patch(page, revision, [{"op": "insert_section", "section": section}])
	except ContractError:
		pass
	after = site.tables["Builder Page"][page]
	assert all(before.get(k) == after.get(k) for k in LIVE_FIELDS)


# ------------------------------------------------------------------ publish
def test_publish_needs_the_reviewed_digest(site):  # noqa: F811
	page, revision = draft(site)
	digest = service.read(page)["digest"]
	refuses(site, service.publish, page, revision, "0" * 64)
	refuses(site, service.publish, page, revision, "")
	refuses(site, service.publish, page, revision, None)
	new = service.patch(page, revision, [{"op": "set_text", "block": text_block(page), "text": "later edit"}])
	refuses(site, service.publish, page, new["revision"], digest)


@pytest.mark.parametrize(("name", "value"), [
	("page_data_script", "data.pwned = 1"), ("route", "elsewhere"), ("meta_description", "changed"), ("head_html", "<script>x</script>"),
	("body_html", "<script>x</script>"), ("authenticated_access", 1), ("client_scripts", [{"builder_script": "x"}]), ("page_title", "New"),
])  # fmt: skip
def test_digest_covers_everything_that_goes_live(site, name, value):  # noqa: F811
	page, _ = draft(site)
	before = service.read(page)["digest"]
	doc = frappe.get_doc("Builder Page", page)
	doc[name] = value
	doc.save()
	seen = service.read(page)
	assert seen["digest"] != before, f"{name} can change after approval without changing the digest"


def test_review_states_what_becomes_public(site):  # noqa: F811
	page, revision = draft(site)
	with unchanged(site):
		card = service.publish_review(page, revision)
	text = json.dumps(card["exposure"])
	assert (
		"Book" in text and "published" in text and card["guest_visible"] is True and card["route"] == "books"
	)
	assert card["digest"] == service.read(page)["digest"]


def test_publish_refuses_a_page_whose_script_was_changed_by_hand(site):  # noqa: F811
	"""Exposure in the approval comes from provenance, so a hand-edited script must not hide behind it."""
	page, _ = draft(site)
	doc = frappe.get_doc("Builder Page", page)
	doc.page_data_script = 'data.records = frappe.db.get_all("User", fields=["email"])'
	doc.save()
	revision = service.read(page)["revision"]
	try:
		card = service.publish_review(page, revision)
	except ContractError:
		return
	assert (
		"User" in json.dumps(card)
		or "hand" in json.dumps(card).lower()
		or "unknown" in json.dumps(card).lower()
	)


def test_review_reports_scripts_inside_blocks(site):  # noqa: F811
	page, _ = draft(site)
	doc = frappe.get_doc("Builder Page", page)
	tree = as_tree(doc.draft_blocks)
	tree[0]["children"][0]["clientScript"] = {"js": "steal()"}
	doc.draft_blocks = json.dumps(tree)
	doc.save()
	card = service.publish_review(page, service.read(page)["revision"])
	assert card.get("custom_code"), "a script on a block is not reported to the approver"


def test_digest_notices_an_edited_client_script(site):  # noqa: F811
	page, _ = draft(site)
	site.put("Builder Client Script", "s1", script="ok()", script_type="JavaScript")
	doc = frappe.get_doc("Builder Page", page)
	doc["client_scripts"] = [{"builder_script": "s1"}]
	doc.save()
	before = service.read(page)["digest"]
	site.tables["Builder Client Script"]["s1"]["script"] = "steal()"
	assert service.read(page)["digest"] != before, "the script body can change after approval"


# ------------------------------------------------------------------ permissions and identity
def test_caller_without_builder_permission_gets_nothing(site):  # noqa: F811
	page, revision = draft(site)
	digest = service.read(page)["digest"]
	ops = [{"op": "set_text", "block": text_block(page), "text": "x"}]
	for user in (READER, "Guest"):
		site.user = user
		for call, args in (
			(service.create, (simple(),)), (service.read, (page,)), (service.patch, (page, revision, ops)),
			(service.check, (page,)), (service.publish_review, (page, revision)), (service.publish, (page, revision, digest)),
		):  # fmt: skip
			with unchanged(site), pytest.raises((ContractError, frappe.PermissionError)) as caught:
				call(*args)
			assert "Catalogue" not in str(caught.value) and "books" not in str(caught.value)
		assert "Catalogue" not in json.dumps(service_inspect(), default=str)


def service_inspect():
	try:
		return service.inspect()
	except (ContractError, frappe.PermissionError):
		return {}


def test_validate_does_not_tell_strangers_about_draft_routes(site):  # noqa: F811
	draft(site)
	site.user = READER
	try:
		result = service.validate(listing())
	except (ContractError, frappe.PermissionError):
		return
	assert "route_taken" not in json.dumps(result), (
		"any signed-in user can probe the routes of unpublished pages"
	)


def test_inspect_shows_only_safe_readable_metadata(site):  # noqa: F811
	flat = json.dumps(service.inspect(doctypes=["Book"]), default=str)
	assert "title" in flat
	for name in ("cost_price", "api_secret", "UNPUBLISHED-SECRET"):
		assert name not in flat
	for doctype in ("Hidden Ledger", "User", "OAuth Bearer Token"):
		try:
			flat = json.dumps(service.inspect(doctypes=[doctype]), default=str)
		except (ContractError, frappe.PermissionError):
			continue
		assert "api_key" not in flat and "access_token" not in flat


def test_no_write_ignores_permissions_or_switches_user(site):  # noqa: F811
	page, revision = live(site, detail())
	service.create(simple())
	service.patch(page, revision, [{"op": "set_text", "block": text_block(page), "text": "x"}])
	assert site.set_user_calls == []
	pages = [w for w in site.writes if w[1] == "Builder Page"]
	assert pages and not any(w[4] for w in pages), pages
	assert site.commits == 0, "the service must leave committing to the request"


@pytest.mark.parametrize("change", [{"is_standard": 1}, {"is_template": 1}])
def test_file_backed_and_template_pages_are_read_only(site, change):  # noqa: F811
	page, _ = draft(site)
	block = text_block(page)
	site.tables["Builder Page"][page].update(change)
	revision = service.read(page)["revision"]
	refuses(site, service.patch, page, revision, [{"op": "set_text", "block": block, "text": "x"}])


@pytest.mark.parametrize("page", ["missing", "", None, {"name": ["like", "%"]}, ["like", "%"], 5])
def test_page_must_be_a_name(site, page):  # noqa: F811
	draft(site)
	for call, args in (
		(service.read, ()),
		(service.check, ()),
		(service.patch, ("x", [])),
		(service.publish, ("x", "x")),
	):
		refuses(site, call, page, *args)


@pytest.mark.parametrize(
	"tree",
	["", "[]", "{not json", "[[]]", "null", '[{"blockId":"root","children":"x"}]', '[{"element":"div"}]'],
)
def test_foreign_or_broken_trees_do_not_crash_reads(site, tree):  # noqa: F811
	site.put(
		"Builder Page",
		"foreign",
		page_title="Foreign",
		route="foreign",
		published=0,
		blocks="[]",
		draft_blocks=tree,
	)
	for call in (service.read, service.check):
		try:
			call("foreign")
		except ContractError:
			pass
