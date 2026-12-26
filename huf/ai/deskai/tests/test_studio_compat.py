"""Huf pages against Studio's own rules: containers, landmarks, component slots, page titles and older pages."""

# ruff: noqa: S101

import copy
import json
from pathlib import Path
from types import FunctionType, SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.restore import studio_draft, studio_patch
from huf.ai.deskai.restore.studio_patch_rules import walk
from huf.ai.deskai.studio_authoring import (
	api,
	component_packaging,
	existing_app,
	generic_packaging,
	plan_store,
)
from huf.ai.deskai.studio_authoring.blocks.data import data_table
from huf.ai.deskai.studio_authoring.layout import compile_plan
from huf.ai.deskai.studio_authoring.plan import compile_page
from huf.ai.deskai.studio_authoring.validator import check_page_titles
from huf.ai.deskai.tools import read_tools

GOLDEN = json.loads((Path(__file__).parent / "golden" / "studio_sample_plan.golden.json").read_text())
PAGES = {page["id"]: page["blocks"] for page in GOLDEN["compiled"]}


def as_v1(blocks):
	"""The same tree as pages compiled before layout divs named their element."""
	blocks = copy.deepcopy(blocks)
	for block in walk(blocks):
		role = (block.pop("attributes", None) or {}).get("role")
		if role:
			block["originalElement"] = {"main": "main", "navigation": "nav"}[role]
		elif block.get("originalElement") == "div":
			del block["originalElement"]
	return blocks


def resolve(monkeypatch, blocks, section_id, text_block_id):
	"""Run the text tool's server-side resolver on a draft."""
	page = SimpleNamespace(draft_blocks=json.dumps(blocks), blocks="[]", is_standard=0, check_permission=lambda p: None, reject_if_stale=lambda m: None)
	app = SimpleNamespace(is_standard=0, check_permission=lambda p: None)
	monkeypatch.setattr(studio_draft, "studio_draft_supported", lambda: True)
	monkeypatch.setattr(studio_draft, "_load_target", lambda *a, **k: (page, app))
	return studio_draft.preview_section_text(
		{"version": 1, "app_name": "a", "page_name": "p", "section_id": section_id, "text_block_id": text_block_id, "text": "New", "known_modified": "m"}
	)


@pytest.mark.parametrize("shape", [lambda blocks: blocks, as_v1], ids=["current", "before_original_element"])
@pytest.mark.parametrize("page_id", sorted(PAGES))
def test_every_golden_text_block_is_reachable_by_the_text_tool(monkeypatch, page_id, shape):
	monkeypatch.setattr(read_tools, "MAX_OUTLINE", 10_000)
	blocks = shape(PAGES[page_id])
	texts = {b["componentId"]: b["componentProps"]["text"] for b in walk(blocks) if b["componentName"] == "TextBlock"}
	rows = {row["text_block_id"]: row["section_id"] for row in read_tools._outline(blocks)}
	assert texts and set(rows) == set(texts)
	for block_id, text in texts.items():
		if studio_draft.FORBIDDEN_CONTENT.search(text):  # found, then refused because its text is an expression
			with pytest.raises(ContractError, match="dynamic or active content"):
				resolve(monkeypatch, blocks, rows[block_id], block_id)
		else:
			assert resolve(monkeypatch, blocks, rows[block_id], block_id) == text


def outline_page():
	return compile_page({"title": "Home", "intro": "Hi", "sections": [{"heading": "One", "body": "Two"}]})


@pytest.mark.parametrize(
	"blocks",
	[*PAGES.values(), outline_page(), [component_packaging._component_block()], [generic_packaging._component_block()]],
)
def test_every_compiled_div_is_a_studio_container(blocks):
	# Studio's Block.isContainer accepts "div" and "header"; "body" marks the root.
	assert {b.get("originalElement") for b in walk(blocks) if b["componentName"] == "div"} <= {"div", "header", "body"}


def test_landmarks_are_roles():
	for blocks in PAGES.values():
		assert sorted(b["attributes"]["role"] for b in walk(blocks) if "attributes" in b) == ["main", "navigation"]


# ---------------------------------------------------------------- plan records of older pages
def record_and_blocks():
	plan = json.loads(json.dumps(GOLDEN["normalized"]))
	page_id = plan["pages"][0]["id"]
	blocks = next(p["blocks"] for p in compile_plan(plan) if p["id"] == page_id)
	return plan_store.make_record("page-1", page_id, plan, blocks), blocks


def test_untouched_version_1_page_keeps_provenance_and_stays_regenerable():
	record, blocks = record_and_blocks()
	assert record["v"] == 2 and plan_store.regenerable(record, blocks)
	old = as_v1(blocks)
	old_record = {**record, "v": 1, "blocks_sha256": plan_store.digest(old)}
	for draft in (old, json.dumps(old)):
		assert plan_store.provenance(old_record, draft) == plan_store.HUF_PLAN
		assert plan_store.regenerable(old_record, draft)
	old[0]["children"][0]["baseStyles"]["gap"] = "1px"
	assert plan_store.provenance(old_record, old) == plan_store.CUSTOMIZED
	assert not plan_store.regenerable(old_record, old)
	assert plan_store.provenance({**record, "v": 3}, blocks) == plan_store.CUSTOMIZED


# ---------------------------------------------------------------- component slots
def slotted():
	slot_text = {"componentId": "slot-text", "componentName": "TextBlock", "componentProps": {"text": "In a slot"}}
	box = {"componentId": "slot-box", "componentName": "div", "originalElement": "div", "children": [slot_text]}
	card = {"componentId": "card", "componentName": "Card", "componentSlots": {"actions": {"slotName": "actions", "slotContent": [box]}, "title": {"slotContent": "Plain"}}}
	return [{"componentId": "root", "componentName": "div", "originalElement": "body", "children": [card]}]


def test_slot_blocks_are_read_patched_and_checked(monkeypatch):
	blocks = slotted()
	assert [b["componentId"] for b in walk(blocks)] == ["root", "card", "slot-box", "slot-text"]
	assert read_tools._outline(blocks) == [{"section_id": "slot-box", "text_block_id": "slot-text", "text": "In a slot"}]
	assert resolve(monkeypatch, blocks, "slot-box", "slot-text") == "In a slot"
	tree = studio_patch.compact_tree(blocks)
	assert tree["blocks"] == 4 and tree["tree"][0]["c"][0]["s"][0]["c"][0]["id"] == "slot-text"
	assert studio_patch.compact_tree(blocks, depth=2)["tree"][0]["c"][0]["more"] == 2
	out, _, _ = studio_patch.apply_patch(blocks, [], [{"op": "set_text", "target": "slot-text", "text": "Changed"}])
	assert studio_patch.find_block(out, "slot-text")[0]["componentProps"]["text"] == "Changed"
	out, _, _ = studio_patch.apply_patch(blocks, [], [{"op": "remove", "target": "slot-box"}])
	assert [b["componentId"] for b in walk(out)] == ["root", "card"]


def test_duplicate_id_inside_a_slot_is_rejected():
	blocks = slotted()
	blocks[0]["children"].append({"componentId": "slot-text", "componentName": "Badge"})
	with pytest.raises(ContractError, match="unique componentId"):
		studio_patch.validate_tree(blocks)


def test_insert_accepts_layout_divs_of_older_pages_and_marks_new_ones():
	blocks = as_v1(next(iter(PAGES.values())))
	op = {"op": "insert", "parent": "content-inner", "kind": "heading", "spec": {"text": "More"}}
	out, _, diff = studio_patch.apply_patch(blocks, [], [op])
	assert diff[0]["op"] == "insert" and len(list(walk(out))) > len(list(walk(blocks)))


# ---------------------------------------------------------------- page titles
@pytest.mark.parametrize("titles", [["Home", "Home"], ["Open loans", "Open-loans"], ["Open loans", "open_loans"], ["In/out"], ["In\\out"], [".."]])
def test_titles_studio_would_refuse_fail_validation(titles):
	with pytest.raises(ContractError, match="[Pp]age title"):
		check_page_titles(titles)


def test_titles_studio_accepts_pass():
	check_page_titles(["Open loans", "Open loans 2", "Q&A: loans"])


def test_new_title_that_collides_with_an_existing_page_is_refused(monkeypatch):
	rows = [{"name": "p1", "page_name": "p1", "page_title": "Open loans", "route": "/"}]
	monkeypatch.setattr(existing_app, "existing_pages", lambda app: rows)
	with pytest.raises(ContractError, match=r"'Open-loans' is already used in library .by 'Open loans'"):
		existing_app.check_conflicts("library", {"pages": [{"title": "Open-loans", "route": "/x"}]})
	assert existing_app.check_conflicts("library", {"pages": [{"title": "Due loans", "route": "/x"}]}) == rows


@pytest.mark.skipif(not isinstance(api.propose_studio_app_draft, FunctionType), reason="needs the real frappe.whitelist")
def test_title_conflict_stops_the_proposal_before_an_approval_is_issued(monkeypatch):
	plan = {"app": {"slug": "library"}, "pages": [{"title": "Open-loans", "route": "/x"}]}
	issued = []
	monkeypatch.setattr(api, "_request", lambda *a, **k: ({}, {}))
	monkeypatch.setattr(api, "_require_policy", lambda kind: 1)
	monkeypatch.setattr(api, "_review", lambda action: {"args": {"blueprint": plan}})
	monkeypatch.setattr(api.action_claims, "issue_approval", lambda *a, **k: issued.append(1))
	monkeypatch.setattr(existing_app, "find", lambda blueprint: "library")
	monkeypatch.setattr(existing_app, "existing_pages", lambda app: [{"page_title": "Open loans", "route": "/"}])

	def throw(message, exc=None):
		raise ContractError(message)

	monkeypatch.setattr(api, "frappe", SimpleNamespace(throw=throw, ValidationError=ValueError))
	with pytest.raises(ContractError, match="already used"):
		api.propose_studio_app_draft({})
	assert not issued


# ---------------------------------------------------------------- phone rows
def test_only_one_badge_sits_beside_the_title_on_a_phone():
	columns = [
		{"field": "description", "label": "Task", "kind": "text"},
		{"field": "status", "label": "Status", "kind": "badge"},
		{"field": "priority", "label": "Priority", "kind": "badge"},
		{"field": "date", "label": "Due", "kind": "date"},
	]
	badge = data_table._phone_badge(columns)
	cells = [data_table._cell(c, 1, i, {}, phone_badge=badge) for i, c in enumerate(columns, start=1)]
	visible = [c["tabletStyles"] for c in cells if c["tabletStyles"].get("display") != "none"]
	places = [(style["gridColumn"], style["gridRow"]) for style in visible]
	assert places == [("1", "1"), ("2", "1")]  # the title and the first badge, never on top of each other
	meta = data_table._meta_line(columns, 1, {})["componentProps"]["text"]
	assert "dataItem.priority" in meta and "dataItem.date" in meta and "dataItem.status" not in meta
