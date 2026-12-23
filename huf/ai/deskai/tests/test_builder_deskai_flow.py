"""The whole DeskAI path against the real engine and sections: propose, confirm, patch, publish, on an in-memory site."""

# ruff: noqa: S101

import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from huf.ai.deskai.builder_authoring import api, examples, publish_api
from huf.ai.deskai.modes import approval_modes
from huf.ai.deskai.quality.render import job
from huf.ai.deskai.tests import builder_engine_fake as engine
from huf.ai.deskai.tests import builder_fakes as fakes
from huf.ai.deskai.tools import builder_tools, session

PAGE = "Builder Page"
CONTEXT = {
	"context_id": "ctx-1", "site": fakes.SITE, "user": fakes.ACTOR, "route": "/app", "doctype": None, "docname": None,
}  # fmt: skip
CONFIRM = {
	api.CONFIRM_PAGE: api.confirm_builder_page,
	api.CONFIRM_PATCH: api.confirm_builder_patch,
	publish_api.CONFIRM_METHOD: publish_api.confirm_builder_publish,
}
COURSE = [
	("course_name", "Data"),
	("start_date", "Date"),
	("campus", "Data"),
	("short_description", "Small Text"),
	("status", "Select", {"options": "Draft\nOpen\nClosed"}),
	("slug", "Data", {"unique": 1}),
	("teacher_salary", "Currency"),
]


def _preview(doc):
	"""As much of a render as the engine reads: a body and one marker per section."""
	tree = json.loads(doc.get("draft_blocks") or doc.get("blocks"))
	marks = [(s.get("customAttributes") or {}).get("data-section") for s in tree[0]["children"]]
	return "<body><h1>x</h1>" + "".join(f'<section data-section="{m}"></section>' for m in marks if m) + "</body>"


@pytest.fixture
def site(monkeypatch):
	site = engine.install(monkeypatch, real_sections=True)
	desk = fakes.fake_frappe((api.PAGE_KIND, api.PATCH_KIND, publish_api.ACTION_KIND))
	site.add_meta("Course", "Training", COURSE)
	site.add_rows(
		"Course",
		[
			{"name": "C1", "course_name": "Welding", "start_date": date(2026, 2, 3), "status": "Open", "slug": "welding"},
			{"name": "C2", "course_name": "Secret", "start_date": date(2026, 2, 9), "status": "Draft", "slug": "secret"},
		],
	)
	stored = site.get_doc

	def get_doc(first, name=None, **kw):
		if name == api.SETTINGS_DOCTYPE:
			return desk.settings
		doc = stored(first, name, **kw)
		if not isinstance(first, dict) and first == PAGE:

			def check_permission(ptype="read"):
				if not site.has_permission(PAGE, ptype):
					raise fakes.PermissionDenied(ptype)

			doc.__dict__.update(check_permission=check_permission, get_preview_html=lambda: _preview(doc))
		return doc

	def has_permission(doctype, ptype="read", doc=None, throw=False):
		allowed = (doctype, ptype) not in site.denied
		if throw and not allowed:
			raise fakes.PermissionDenied(ptype)
		return allowed

	site.get_doc, site.has_permission = get_doc, has_permission
	site.session.user, site.local.site, site.throw, site.log_error = fakes.ACTOR, fakes.SITE, desk.throw, Mock()
	site.db.commit = Mock()
	for name in ("AuthenticationError", "PermissionError", "ValidationError", "TimestampMismatchError"):
		setattr(site, name, getattr(desk, name))
	site.claims = fakes.Claims()
	for module in (api, publish_api):
		monkeypatch.setattr(module, "action_claims", site.claims)
	for module in (api, publish_api, builder_tools, session):
		monkeypatch.setattr(module, "frappe", site)
	monkeypatch.setattr(builder_tools, "_require_capability", lambda name: None)
	monkeypatch.setattr(approval_modes, "maybe_auto_apply", lambda proposal, **_: proposal)
	monkeypatch.setattr(job, "enqueue_result_render", Mock())
	return site


def call(tool, **arguments):
	return getattr(builder_tools, tool).__wrapped__(dict(CONTEXT), "c1", **arguments)


def confirm(site, proposal):
	"""What the card's Apply button posts."""
	method = proposal["confirm"]["method"]
	site.local.request = SimpleNamespace(method="POST", path=f"/api/method/{method}")
	return CONFIRM[method](json.loads(json.dumps(proposal["confirm"]["payload"])))


def heading_block(page, text):
	outline = call("deskai_builder_inspect", page=page)["result"]["outline"]
	return next(line.split()[0] for line in outline.splitlines() if f'"{text}' in line)


def test_a_page_goes_from_request_to_live_and_only_after_each_approval(site):
	spec = call("deskai_builder_inspect", example="listing")["result"]["spec"]

	proposal = call("deskai_propose_builder_page", spec=spec)
	assert proposal["status"] == "proposed" and not site.tables.get(PAGE)
	assert proposal["review"]["exposure"]["matching_records"] == 1
	made = confirm(site, proposal)
	page = made["page"]
	row = lambda: site.tables[PAGE][page]  # noqa: E731
	assert made["status"] == "draft_created" and made["editor_url"] == f"/builder/page/{page}"
	assert row()["published"] == 0 and row()["blocks"] == "[]"
	assert "teacher_salary" not in row()["page_data_script"]

	target = heading_block(page, "Learn a trade after work")
	ops = [{"op": "set_text", "block": target, "text": "Learn a trade this spring"}]
	before = row()["draft_blocks"]
	proposal = call("deskai_propose_builder_patch", page="/courses", ops=ops)
	change = proposal["review"]["diff"][0]
	assert (change["what"], change["before"], change["after"]) == ("text", "Learn a trade after work", "Learn a trade this spring")
	assert row()["draft_blocks"] == before
	edited = confirm(site, proposal)
	assert (edited["status"], edited["changes"]) == ("draft_updated", 1)
	assert "this spring" in row()["draft_blocks"] and row()["published"] == 0

	proposal = call("deskai_propose_builder_publish", page=page)
	assert proposal["review"]["guest_visible"] is True
	assert proposal["review"]["exposure"]["doctype"] == "Course"
	assert row()["published"] == 0
	live = confirm(site, proposal)
	assert (live["status"], live["route"]) == ("published_verified", "courses")
	assert row()["published"] == 1 and "this spring" in row()["blocks"] and not row()["draft_blocks"]
	assert site.claims.outcomes == ["Applied"] * 3


def test_an_edit_between_review_and_apply_stops_both_patch_and_publish(site):
	page = confirm(site, call("deskai_propose_builder_page", spec=examples.get("listing")["spec"]))["page"]
	ops = [{"op": "set_text", "block": heading_block(page, "Learn a trade after work"), "text": "Mine"}]
	for tool, arguments in (("deskai_propose_builder_patch", {"ops": ops}), ("deskai_propose_builder_publish", {})):
		proposal = call(tool, page=page, **arguments)
		site.tables[PAGE][page]["modified"] = site.stamp()  # somebody saved it in the Builder editor
		stored = json.dumps(site.tables[PAGE][page], default=str)
		with pytest.raises(fakes.Stale, match="changed since"):
			confirm(site, proposal)
		assert json.dumps(site.tables[PAGE][page], default=str) == stored


def test_every_problem_of_a_spec_reaches_the_model_and_nothing_is_written(site):
	spec = examples.get("listing")["spec"]
	del spec["source"]["public_filter"]
	spec["source"]["fields"]["meta"] = ["teacher_salary"]
	spec["route"] = "Bad Route"
	with pytest.raises(fakes.Invalid) as caught:
		call("deskai_propose_builder_page", spec=spec)
	for path in ("route:", "source.public_filter:", "source.fields.meta"):
		assert path in str(caught.value)
	assert not site.writes


def test_unknown_example_names_the_valid_ones(site):
	with pytest.raises(session.ToolError, match="landing-photo"):
		call("deskai_builder_inspect", example="shop")


def test_after_an_automatic_apply_the_model_can_edit_and_publish_without_reading(site, monkeypatch):
	def apply_now(proposal, **_):
		applied = {key: value for key, value in proposal.items() if key != "confirm"}
		return {**applied, "status": "auto_applied", "applied": True, "outcome": confirm(site, proposal)}

	monkeypatch.setattr(approval_modes, "maybe_auto_apply", apply_now)
	made = call("deskai_propose_builder_page", spec=examples.get("listing")["spec"])
	assert made["page"] in site.tables[PAGE] and made["quality_findings"]
	assert "propose again" not in made["repair_notice"]
	assert f"page {made['page']}, revision {made['revision']}" in made["repair_notice"]
	ops = [{"op": "set_text", "block": heading_block(made["page"], "Learn a trade after work"), "text": "Hi"}]
	edited = call("deskai_propose_builder_patch", page=made["page"], revision=made["revision"], ops=ops)
	assert edited["revision"] != made["revision"]
	live = call("deskai_propose_builder_publish", page=edited["page"])
	assert live["outcome"]["status"] == "published_verified"
	assert live["revision"] == call("deskai_builder_inspect", page=made["page"])["result"]["revision"]


def test_records_added_by_a_patch_are_shown_and_bound(site):
	page = confirm(site, call("deskai_propose_builder_page", spec=examples.get("simple")["spec"]))["page"]
	source = {"doctype": "Course", "fields": {"title": "course_name"}, "public_filter": {"status": "Open"}}
	ops = [{"op": "insert_section", "section": {"kind": "collection", "heading": "Open courses"}, "source": source}]
	proposal = call("deskai_propose_builder_patch", page=page, ops=ops)
	assert proposal["review"]["exposure"]["doctype"] == "Course"
	assert proposal["review"]["data_waits_for_publish"] is False
	assert confirm(site, proposal)["status"] == "draft_updated"
	review = call("deskai_propose_builder_publish", page=page)["review"]
	assert review["exposure"]["doctype"] == "Course"
