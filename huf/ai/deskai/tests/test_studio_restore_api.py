"""Exercise the Studio restore approval boundary, stale refusal and live verification."""

# ruff: noqa: S101, TRY003

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest
import requests

from huf.ai.deskai import studio_publish_api as publish
from huf.ai.deskai.action_policy import assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.restore import studio_restore_api as api

ACTOR = "editor@example.test"
SITE = "huf.example.test"
PUBLISHED_REVISION = "2026-12-01 12:09:00"
RESTORED_REVISION = "2026-12-01 12:20:00"
SOURCE_ID = "s" * 43
APPROVAL_ID = "x" * 43
NEW = [{"componentId": "root", "componentName": "div", "children": [{"componentId": "h"}]}]
PREVIOUS = [{"componentId": "root", "componentName": "div", "children": [{"componentId": "old"}]}]
BUNDLE = "/files/app_builds/internal_tools/assets/studioRenderer-abc.js"
ROUTE_HTML = f'<html><script type="module" src="{BUNDLE}" crossorigin></script></html>'


def request():
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "canvas-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/app/studio-page/dashboard",
			"doctype": "Studio Page",
			"docname": "dashboard",
			"modified": PUBLISHED_REVISION,
		},
		"action": {
			"version": 1,
			"kind": "studio_restore_page",
			"target": {"doctype": "Studio Page", "docname": "dashboard"},
			"context_id": "canvas-1",
			"expected_revision": PUBLISHED_REVISION,
			"idempotency_key": "restore-request-1",
			"args": {"app_name": "internal_tools", "source_approval_id": SOURCE_ID},
		},
	}


def served_page(blocks):
	return SimpleNamespace(
		status_code=200, text=ROUTE_HTML, json=lambda: {"message": {"blocks": json.dumps(blocks)}}
	)


def snapshot(**changes):
	value = {
		"version": 1,
		"app_name": "internal_tools",
		"page_name": "dashboard",
		"previous_blocks": PREVIOUS,
		"previous_sha256": publish._blocks_digest(PREVIOUS),
		"published_sha256": publish._blocks_digest(NEW),
		"published_revision": PUBLISHED_REVISION,
	}
	return {**value, **changes}


@pytest.fixture
def boundary(monkeypatch):
	settings = SimpleNamespace(
		enabled=1,
		default_agent=None,
		allowed_actions='["studio_restore_page"]',
		launcher_position="bottom-right",
		launcher_style="icon",
		voice_enabled=0,
		cutover_status="Suppression Verified",
		policy_generation=4,
	)
	page = Mock()
	page.name = "dashboard"
	page.page_title = "Dashboard"
	page.studio_app = "internal_tools"
	page.route = "/dashboard"
	page.allow_guest = 1
	page.is_standard = 0
	page.published = 1
	page.modified = PUBLISHED_REVISION
	page.draft_blocks = None
	page.blocks = json.dumps(NEW)

	def save_draft(draft_blocks, known_modified=None):
		assert known_modified == PUBLISHED_REVISION
		page.draft_blocks = draft_blocks
		page.modified = "2026-12-01 12:19:00"

	def do_publish(known_modified=None):
		assert known_modified == page.modified
		page.published = 1
		page.blocks, page.draft_blocks = page.draft_blocks, None
		page.modified = RESTORED_REVISION
		return {"unresolved_variants": []}

	page.save_draft.side_effect = save_draft
	page.publish.side_effect = do_publish
	app = Mock()
	app.name = "internal_tools"
	app.route = "internal_tools"
	app.is_standard = 0
	order = Mock()
	source = {
		"name": SOURCE_ID,
		"site": SITE,
		"action_kind": "studio_publish_page",
		"target_doctype": "Studio Page",
		"target_name": "dashboard",
		"status": "Applied (unverified)",
		"restore_snapshot": json.dumps(snapshot()),
	}

	def get_doc(doctype, name=None, for_update=False):
		return {api.SETTINGS_DOCTYPE: settings, "Studio Page": page, "Studio App": app}[doctype]

	def throw(message, error):
		raise error(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(
			site=SITE,
			request=SimpleNamespace(
				method="POST",
				path="/api/method/huf.ai.deskai.restore.studio_restore_api.confirm_studio_restore",
				host_url="http://huf.example.test:8000/",
				cookies={"sid": "abc"},
			),
		),
		conf={},
		db=order.db,
		get_doc=get_doc,
		log_error=order.log_error,
		throw=throw,
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
		TimestampMismatchError=frappe.TimestampMismatchError,
	)
	monkeypatch.setattr(api, "frappe", server)
	monkeypatch.setattr(publish, "frappe", server)

	bindings = {}

	def binding(action, generation):
		return build_binding(
			action,
			actor=server.session.user,
			site=server.local.site,
			policy_generation=generation,
			expires_at=1200,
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
	monkeypatch.setattr(api.action_claims, "mark_unverified", order.mark_unverified)
	monkeypatch.setattr(api.action_claims, "mark_undone", order.mark_undone)
	monkeypatch.setattr(api.action_claims, "load_restore_source", lambda _id: dict(source))
	monkeypatch.setattr(publish, "_can_build_bundle", lambda: True)
	order.get = Mock(side_effect=lambda url, **kwargs: served_page(PREVIOUS))
	monkeypatch.setattr(publish.requests, "get", order.get)
	return SimpleNamespace(order=order, server=server, page=page, app=app, settings=settings, source=source)


def propose_and_confirm(boundary):
	payload = request()
	payload["approval_id"] = api.propose_studio_restore(payload)["approval_id"]
	return payload


def test_proposal_reviews_previous_revision_against_current_without_writing(boundary):
	proposal = api.propose_studio_restore(json.dumps(request()))

	assert len(proposal["approval_id"]) >= 32
	assert proposal["restore_sha256"] == publish._blocks_digest(PREVIOUS)
	assert proposal["current_sha256"] == publish._blocks_digest(NEW)
	assert proposal["source_approval_id"] == SOURCE_ID
	assert proposal["reviewed_revision"] == PUBLISHED_REVISION
	boundary.page.save_draft.assert_not_called()
	boundary.page.publish.assert_not_called()
	boundary.order.db.commit.assert_not_called()


def test_confirm_restores_with_native_apis_and_reports_success_only_after_served_check(boundary):
	payload = propose_and_confirm(boundary)
	boundary.order.reset_mock()
	calls = []
	boundary.page.save_draft.side_effect = lambda *a, **k: calls.append("save_draft")
	boundary.page.publish.side_effect = lambda **k: (
		calls.append("publish"),
		setattr(boundary.page, "blocks", json.dumps(PREVIOUS)),
		setattr(boundary.page, "draft_blocks", None),
		setattr(boundary.page, "modified", RESTORED_REVISION),
		{"unresolved_variants": []},
	)[-1]
	boundary.order.db.commit.side_effect = lambda: calls.append("commit")
	boundary.app.build_app_bundle.side_effect = lambda: calls.append("build")
	boundary.order.get.side_effect = lambda url, **kw: (calls.append("get"), served_page(PREVIOUS))[1]

	result = api.confirm_studio_restore(payload)

	assert calls == ["save_draft", "publish", "commit", "build", "get", "get", "get"]
	assert result["status"] == "restored_verified"
	assert result["stored_revision"] == RESTORED_REVISION
	assert result["served"]["served_sha256"] == publish._blocks_digest(PREVIOUS)
	boundary.order.mark_unverified.assert_not_called()


@pytest.mark.parametrize("failure", ["build", "stale_content", "route", "network", "bundle_404"])
def test_restore_never_reports_success_after_build_or_verify_failure(boundary, failure):
	payload = propose_and_confirm(boundary)
	if failure == "build":
		boundary.app.build_app_bundle.side_effect = RuntimeError("vite failed")
	elif failure == "stale_content":
		boundary.order.get.side_effect = lambda url, **kw: served_page(NEW)
	elif failure == "route":
		boundary.order.get.side_effect = lambda url, **kw: (
			SimpleNamespace(status_code=404) if "internal_tools/dash" in url else served_page(PREVIOUS)
		)
	elif failure == "bundle_404":
		boundary.order.get.side_effect = lambda url, **kw: (
			SimpleNamespace(status_code=404) if url.endswith(".js") else served_page(PREVIOUS)
		)
	else:
		boundary.order.get.side_effect = requests.ConnectionError("down")

	result = api.confirm_studio_restore(payload)

	assert result["status"] == "restored_unverified"
	assert result["remediation"]
	assert "served" not in result
	boundary.order.mark_unverified.assert_called_once_with(payload["approval_id"], "build_or_verify_failed")
	assert boundary.order.db.commit.call_count == 2


def test_unexpected_verification_crash_is_reported_not_raised(boundary):
	payload = propose_and_confirm(boundary)
	boundary.order.get.side_effect = AttributeError("surprise")
	assert api.confirm_studio_restore(payload)["status"] == "restored_unverified"


def test_page_edited_after_publish_refuses_restore(boundary):
	payload = propose_and_confirm(boundary)
	boundary.page.modified = "2026-12-01 12:30:00"

	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_studio_restore(payload)

	boundary.page.save_draft.assert_not_called()
	boundary.order.db.commit.assert_not_called()


def test_a_fresh_review_of_a_page_changed_since_publish_is_refused_at_proposal(boundary):
	boundary.page.modified = "2026-12-01 12:30:00"
	changed = request()
	changed["context"]["modified"] = changed["action"]["expected_revision"] = boundary.page.modified

	with pytest.raises(frappe.ValidationError, match="changed after it was published"):
		api.propose_studio_restore(changed)

	boundary.order.issue.assert_not_called()


@pytest.mark.parametrize("change", ["blocks", "draft", "unpublished"])
def test_content_or_state_changed_without_a_new_revision_is_refused(boundary, change):
	if change == "blocks":
		boundary.page.blocks = json.dumps([*NEW, {"componentId": "extra"}])
	elif change == "draft":
		boundary.page.draft_blocks = json.dumps(PREVIOUS)
	else:
		boundary.page.published = 0

	with pytest.raises(frappe.ValidationError, match="changed after it was published"):
		api.propose_studio_restore(request())


@pytest.mark.parametrize(
	("problem", "message"),
	[
		("status", "not verified"),
		("human_verified", "not verified"),
		("undone", "already undone"),
		("page", "does not belong"),
		("kind", "does not belong"),
		("site", "does not belong"),
		("empty", "No previous revision"),
		("tampered", "not intact"),
		("no_blocks", "not intact"),
	],
)
def test_source_publish_must_be_this_pages_unverified_publish_with_an_intact_snapshot(
	boundary, problem, message
):
	source = boundary.source
	if problem == "status":
		source["status"] = "Applied"
	elif problem == "human_verified":
		source.update(status="Applied", approval_source="human")
	elif problem == "undone":
		source["status"] = "Undone"
	elif problem == "page":
		source["target_name"] = "other"
	elif problem == "kind":
		source["action_kind"] = "studio_draft_text"
	elif problem == "site":
		source["site"] = "other.test"
	elif problem == "empty":
		source["restore_snapshot"] = None
	elif problem == "tampered":
		source["restore_snapshot"] = json.dumps(snapshot(previous_blocks=[{"componentId": "evil"}]))
	else:
		source["restore_snapshot"] = json.dumps(snapshot(previous_blocks=[]))

	with pytest.raises(frappe.ValidationError, match=message):
		api.propose_studio_restore(request())

	boundary.order.issue.assert_not_called()


def test_verified_publish_applied_by_an_approval_mode_can_be_restored_and_is_marked_undone(boundary):
	boundary.source.update(status="Applied", approval_source="auto_approved")
	payload = propose_and_confirm(boundary)
	result = api.confirm_studio_restore(payload)
	assert result["status"] == "restored_verified"
	boundary.order.mark_undone.assert_called_once_with(SOURCE_ID, ("Applied (unverified)", "Applied"))


def test_unverified_publish_restore_still_works_and_is_marked_undone(boundary):
	api.confirm_studio_restore(propose_and_confirm(boundary))
	boundary.order.mark_undone.assert_called_once()


def test_replay_of_a_claimed_restore_is_denied_and_does_not_write_again(boundary):
	payload = propose_and_confirm(boundary)
	api.confirm_studio_restore(payload)
	# Rewind the page so only the single-claim rule can stop the replay.
	boundary.page.blocks, boundary.page.modified = json.dumps(NEW), PUBLISHED_REVISION
	boundary.page.save_draft.reset_mock()
	boundary.page.publish.reset_mock()

	with pytest.raises(frappe.ValidationError, match="already been claimed"):
		api.confirm_studio_restore(payload)

	boundary.page.save_draft.assert_not_called()
	boundary.page.publish.assert_not_called()


@pytest.mark.parametrize("drift", ["generation", "disabled", "unlisted", "publish_only", "cutover"])
def test_disable_or_policy_change_during_confirm_blocks_restore(boundary, drift):
	payload = propose_and_confirm(boundary)
	settings = boundary.settings
	if drift == "generation":
		settings.policy_generation += 1
	elif drift == "disabled":
		settings.enabled = 0
		settings.policy_generation += 1
	elif drift == "unlisted":
		settings.allowed_actions = "[]"
	elif drift == "publish_only":
		settings.allowed_actions = '["studio_publish_page"]'
	else:
		settings.cutover_status = "Cutover Required"

	with pytest.raises((frappe.PermissionError, frappe.ValidationError)):
		api.confirm_studio_restore(payload)

	boundary.page.save_draft.assert_not_called()
	boundary.page.publish.assert_not_called()
	boundary.order.db.commit.assert_not_called()
	boundary.order.get.assert_not_called()


def test_publish_permission_does_not_grant_restore(boundary):
	boundary.settings.allowed_actions = '["studio_publish_page"]'

	with pytest.raises(frappe.PermissionError, match="restore is disabled"):
		api.propose_studio_restore(request())

	boundary.order.issue.assert_not_called()


@pytest.mark.parametrize("edit", ["actor", "site", "target", "app", "source", "kind"])
def test_approval_is_bound_to_actor_site_target_args_and_action(boundary, edit):
	payload = propose_and_confirm(boundary)
	if edit == "actor":
		boundary.server.session.user = "other@example.test"
		payload["context"]["user"] = "other@example.test"
	elif edit == "site":
		boundary.server.local.site = "other.test"
		payload["context"]["site"] = "other.test"
	elif edit == "target":
		payload["action"]["target"]["docname"] = "other"
		payload["context"]["docname"] = "other"
	elif edit == "app":
		payload["action"]["args"]["app_name"] = "another_app"
	elif edit == "source":
		payload["action"]["args"]["source_approval_id"] = "t" * 43
	else:
		payload["action"]["kind"] = "studio_publish_page"

	with pytest.raises((frappe.PermissionError, frappe.ValidationError, ContractError)):
		api.confirm_studio_restore(payload)

	boundary.page.save_draft.assert_not_called()
	boundary.page.publish.assert_not_called()


def test_expired_approval_is_denied(boundary):
	payload = propose_and_confirm(boundary)
	boundary.order.claim.side_effect = ContractError("approval expired")

	with pytest.raises(frappe.ValidationError, match="expired"):
		api.confirm_studio_restore(payload)

	boundary.page.publish.assert_not_called()


@pytest.mark.parametrize("http_request", [None, SimpleNamespace(method="POST", path="/api/method/run_agent")])
def test_confirmation_requires_its_direct_http_route(boundary, http_request):
	boundary.server.local.request = http_request

	with pytest.raises(frappe.PermissionError, match="dedicated POST endpoint"):
		api.confirm_studio_restore({**request(), "approval_id": APPROVAL_ID})

	boundary.order.claim.assert_not_called()


def test_native_stale_check_during_restore_stops_before_build(boundary):
	payload = propose_and_confirm(boundary)
	boundary.page.save_draft.side_effect = frappe.TimestampMismatchError("changed")

	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_studio_restore(payload)

	boundary.app.build_app_bundle.assert_not_called()
	boundary.order.db.commit.assert_not_called()


def test_request_shape_is_strict(boundary):
	bad = request()
	bad["action"]["args"] = {"app_name": "internal_tools"}
	with pytest.raises(frappe.ValidationError, match="exactly an app name"):
		api.propose_studio_restore(bad)
	bad = request()
	bad["extra"] = 1
	with pytest.raises(frappe.ValidationError, match="unrecognized"):
		api.propose_studio_restore(bad)
