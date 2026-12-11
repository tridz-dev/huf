"""Exercise the Desk page registration boundary, claim binding and denied states."""

# ruff: noqa: S101, TRY003

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai import action_registry
from huf.ai.deskai import page_action_api as api
from huf.ai.deskai.action_policy import assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError

ACTOR = "Administrator"
SITE = "huf.example.test"
REVISION = "2026-12-01 12:00:00"
APPROVAL_ID = "x" * 43
ISLAND = "insights.dashboard"
ISLAND_URL = "/assets/insights/dist/dashboard.island.js"


def request(**args):
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "ctx-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/app/module-def/Huf",
			"doctype": "Module Def",
			"docname": "Huf",
			"modified": REVISION,
		},
		"action": {
			"version": 1,
			"kind": "desk_page_register",
			"target": {"doctype": "Module Def", "docname": "Huf"},
			"context_id": "ctx-1",
			"expected_revision": REVISION,
			"idempotency_key": "page-request-1",
			"args": {
				"module": "Huf",
				"page_name": "insights-board",
				"title": "Insights Board",
				"island": ISLAND,
				"roles": ["System Manager", "Huf User"],
				**args,
			},
		},
	}


@pytest.fixture
def boundary(monkeypatch):
	settings = SimpleNamespace(
		enabled=1,
		default_agent=None,
		allowed_actions='["desk_page_register"]',
		launcher_position="bottom-right",
		launcher_style="icon",
		voice_enabled=0,
		cutover_status="Suppression Verified",
		policy_generation=4,
	)
	module = Mock()
	module.modified = REVISION
	state = SimpleNamespace(pages={}, user=ACTOR, developer_mode=1, roles={"System Manager", "Huf User"})
	order = Mock()

	def exists(doctype, name=None):
		if doctype == "Page":
			return name in state.pages
		if doctype == "Role":
			return name in state.roles
		return doctype == "Module Def" and name == "Huf"

	def get_value(doctype, name, field=None, **kw):
		if doctype == "Module Def":
			return "huf"
		return 0

	created = []

	def get_doc(doctype, name=None, for_update=False):
		if doctype == api.SETTINGS_DOCTYPE:
			return settings
		if doctype == "Module Def":
			return module
		if doctype == "Page" and isinstance(name, str):
			return state.pages[name]
		if isinstance(doctype, dict):
			spec = doctype

			def insert():
				if state.user != "Administrator":
					raise frappe.PermissionError("Only Administrator can edit")
				if not state.developer_mode:
					raise frappe.ValidationError("Not in Developer Mode")
				page = SimpleNamespace(
					name=spec["page_name"],
					type=spec["type"],
					island=spec["island"],
					module=spec["module"],
					roles=[SimpleNamespace(role=r["role"]) for r in spec["roles"]],
				)
				state.pages[page.name] = page
				created.append(spec)

			return SimpleNamespace(name=spec["page_name"], insert=insert)
		raise AssertionError(doctype)

	def throw(message, error):
		raise error(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(
			site=SITE,
			request=SimpleNamespace(
				method="POST", path="/api/method/huf.ai.deskai.page_action_api.confirm_desk_page"
			),
		),
		conf=SimpleNamespace(get=lambda key, default=None: state.developer_mode),
		db=SimpleNamespace(exists=exists, get_value=get_value),
		get_doc=get_doc,
		get_cached_doc=lambda *a: SimpleNamespace(get_blocked_modules=lambda: []),
		get_installed_apps=lambda: ["frappe", "huf", "insights"],
		has_permission=lambda *a, **kw: True,
		throw=throw,
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
		TimestampMismatchError=frappe.TimestampMismatchError,
		NameError=frappe.NameError,
		DuplicateEntryError=frappe.DuplicateEntryError,
	)
	monkeypatch.setattr(api, "frappe", server)
	monkeypatch.setattr(api, "_require_free_route", lambda name: None)
	islands = {ISLAND: ISLAND_URL}
	monkeypatch.setattr(api, "_require_island", lambda i: islands[i] if i in islands else _raise(i))

	bindings = {}

	def binding(action, generation):
		return build_binding(
			action, actor=server.session.user, site=SITE, policy_generation=generation, expires_at=1200
		)

	def issue(action, *, policy_generation):
		approval_id = f"{len(bindings):02d}" + APPROVAL_ID[2:]
		bindings[approval_id] = binding(action, policy_generation)
		return approval_id

	def claim(approval_id, action, *, policy_generation):
		if approval_id in bindings.get("claimed", ()):
			raise ContractError("approval has already been claimed")
		assert_binding_matches(bindings[approval_id], binding(action, policy_generation), now=1000)
		bindings.setdefault("claimed", set()).add(approval_id)

	order.issue.side_effect = issue
	order.claim.side_effect = claim
	monkeypatch.setattr(api.action_claims, "issue_approval", order.issue)
	monkeypatch.setattr(api.action_claims, "claim_approval", order.claim)
	monkeypatch.setattr(api.action_claims, "recorded_outcome", lambda _id: nullcontext())
	return SimpleNamespace(
		order=order, server=server, settings=settings, module=module, state=state, created=created
	)


def _raise(island):
	raise ContractError(f'Island "{island}" is not installed on this site')


def propose_and_confirm(boundary, **args):
	payload = request(**args)
	payload["approval_id"] = api.propose_desk_page(payload)["approval_id"]
	return payload


def test_kind_is_registered_with_confirmation_required():
	spec = action_registry.get("desk_page_register")
	assert spec.requires_confirmation is True
	assert spec.policy_capability == "desk_page_register"


def test_proposal_reviews_page_without_creating_it(boundary):
	proposal = api.propose_desk_page(json.dumps(request()))

	assert len(proposal["approval_id"]) >= 32
	assert proposal["island"] == ISLAND
	assert proposal["island_js"] == ISLAND_URL
	assert proposal["roles"] == ["Huf User", "System Manager"]
	assert proposal["route"] == "/app/insights-board"
	assert boundary.created == []


def test_confirm_creates_page_and_verifies_stored_registration(boundary):
	result = api.confirm_desk_page(propose_and_confirm(boundary))

	assert result["status"] == "registered_verified"
	assert result["verified"] == {
		"route": "/app/insights-board",
		"island": ISLAND,
		"roles": ["Huf User", "System Manager"],
	}
	assert boundary.created[0]["standard"] == "No"
	assert boundary.created[0]["type"] == "Frappe UI"


def test_unknown_island_is_rejected_at_proposal(boundary):
	with pytest.raises(frappe.ValidationError, match="not installed"):
		api.propose_desk_page(request(island="ghost.island"))
	boundary.order.issue.assert_not_called()


@pytest.mark.parametrize(
	("args", "match"),
	[
		({"roles": []}, "explicit roles"),
		({"roles": ["Guest"]}, "cannot be used"),
		({"roles": ["All"]}, "cannot be used"),
		({"roles": ["Nope"]}, "does not exist"),
		({"roles": ["Huf User", "Huf User"]}, "unique"),
		({"page_name": "Bad Name"}, "lowercase"),
		({"page_name": "x"}, "lowercase"),
		({"extra": 1}, "unrecognized arguments"),
	],
)
def test_malformed_page_arguments_are_rejected(boundary, args, match):
	with pytest.raises(frappe.ValidationError, match=match):
		api.propose_desk_page(request(**args))
	boundary.order.issue.assert_not_called()


def test_extra_args_field_and_module_mismatch_are_rejected(boundary):
	with pytest.raises(frappe.ValidationError, match="must match the action target"):
		api.propose_desk_page(request(module="Other"))


def test_page_island_of_another_page_is_refused():
	with pytest.raises(ContractError):
		api._require_island("huf.page.meeting-recorder")


def test_existing_page_name_is_rejected(boundary):
	boundary.state.pages["insights-board"] = SimpleNamespace()
	with pytest.raises(frappe.ValidationError, match="already exists"):
		api.propose_desk_page(request())


def test_developer_mode_off_is_a_clear_denied_state(boundary):
	boundary.state.developer_mode = 0
	status = api.check_desk_page_eligibility("Huf")
	assert status["eligible"] is False
	assert [d["code"] for d in status["denied"]] == ["developer_mode_off"]
	with pytest.raises(frappe.PermissionError, match="developer mode"):
		api.propose_desk_page(request())
	boundary.order.issue.assert_not_called()


def test_non_administrator_is_a_clear_denied_state(boundary):
	boundary.server.session.user = "editor@example.test"
	status = api.check_desk_page_eligibility()
	assert [d["code"] for d in status["denied"]] == ["administrator_required"]
	payload = request()
	payload["context"]["user"] = "editor@example.test"
	with pytest.raises(frappe.PermissionError, match="Only Administrator"):
		api.propose_desk_page(payload)
	assert boundary.created == []


def test_unknown_module_and_missing_app_are_denied(boundary, monkeypatch):
	assert api.check_desk_page_eligibility("Ghost")["denied"][0]["code"] == "module_unknown"
	monkeypatch.setattr(boundary.server, "get_installed_apps", lambda: ["frappe"])
	assert api.check_desk_page_eligibility("Huf")["denied"][0]["code"] == "module_app_missing"


def test_guest_is_unauthenticated(boundary):
	boundary.server.session.user = "Guest"
	with pytest.raises(frappe.AuthenticationError):
		api.check_desk_page_eligibility()


def test_confirm_requires_dedicated_post_endpoint(boundary):
	payload = propose_and_confirm(boundary)
	boundary.server.local.request.path = "/api/method/frappe.client.get"
	with pytest.raises(frappe.PermissionError, match="dedicated POST"):
		api.confirm_desk_page(payload)
	boundary.server.local.request = None
	with pytest.raises(frappe.PermissionError):
		api.confirm_desk_page(payload)


def test_replay_of_a_claimed_approval_is_denied_and_creates_nothing_twice(boundary):
	payload = propose_and_confirm(boundary)
	api.confirm_desk_page(payload)
	boundary.state.pages.clear()

	with pytest.raises(frappe.ValidationError, match="already been claimed"):
		api.confirm_desk_page(payload)

	assert len(boundary.created) == 1


@pytest.mark.parametrize("drift", ["generation", "disabled", "unlisted", "cutover"])
def test_policy_change_between_propose_and_claim_blocks_creation(boundary, drift):
	payload = propose_and_confirm(boundary)
	settings = boundary.settings
	if drift == "generation":
		settings.policy_generation += 1
	elif drift == "disabled":
		settings.enabled = 0
		settings.policy_generation += 1
	elif drift == "unlisted":
		settings.allowed_actions = '["studio_draft_text"]'
	else:
		settings.cutover_status = "Cutover Required"

	with pytest.raises((frappe.PermissionError, frappe.ValidationError)):
		api.confirm_desk_page(payload)

	assert boundary.created == []


def test_other_action_permission_does_not_grant_page_registration(boundary):
	boundary.settings.allowed_actions = '["studio_publish_page"]'
	with pytest.raises(frappe.PermissionError, match="registration is disabled"):
		api.propose_desk_page(request())


def test_stale_module_revision_is_rejected_at_proposal_and_confirmation(boundary):
	payload = propose_and_confirm(boundary)
	boundary.module.modified = "2026-12-01 12:03:00"

	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_desk_page(payload)
	with pytest.raises(frappe.TimestampMismatchError):
		api.propose_desk_page(request())

	boundary.order.claim.assert_not_called()
	assert boundary.created == []


def test_island_asset_change_after_review_invalidates_approval(boundary, monkeypatch):
	payload = propose_and_confirm(boundary)
	monkeypatch.setattr(api, "_require_island", lambda i: "/assets/insights/dist/other.island.js")

	with pytest.raises(frappe.ValidationError, match="does not match"):
		api.confirm_desk_page(payload)
	assert boundary.created == []


def test_tampered_roles_do_not_match_the_approval(boundary):
	payload = propose_and_confirm(boundary)
	payload["action"]["args"]["roles"] = ["System Manager"]

	with pytest.raises(frappe.ValidationError, match="does not match"):
		api.confirm_desk_page(payload)
	assert boundary.created == []


def test_developer_mode_turned_off_before_confirm_creates_nothing(boundary):
	payload = propose_and_confirm(boundary)
	boundary.state.developer_mode = 0

	with pytest.raises(frappe.PermissionError, match="developer mode"):
		api.confirm_desk_page(payload)
	assert boundary.created == []


def test_mismatched_stored_page_fails_verification(boundary, monkeypatch):
	payload = propose_and_confirm(boundary)
	original = api._create_page

	def tampered(review):
		original(review)
		boundary.state.pages[review["page_name"]].roles = []

	monkeypatch.setattr(api, "_create_page", tampered)
	with pytest.raises(frappe.ValidationError, match="does not match the reviewed"):
		api.confirm_desk_page(payload)


def test_request_shape_and_context_binding_are_enforced(boundary):
	payload = request()
	payload["context"]["user"] = "other@example.test"
	with pytest.raises(frappe.PermissionError):
		api.propose_desk_page(payload)
	payload = request()
	payload["action"]["kind"] = "studio_publish_page"
	with pytest.raises(frappe.ValidationError, match="unsupported"):
		api.propose_desk_page(payload)
	with pytest.raises(frappe.ValidationError, match="valid JSON"):
		api.propose_desk_page("{")
	with pytest.raises(frappe.ValidationError, match="unrecognized"):
		api.propose_desk_page({**request(), "extra": 1})
