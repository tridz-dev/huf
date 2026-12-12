"""Exercise the Studio publish approval boundary, claim binding and live verification."""

# ruff: noqa: S101, TRY003

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest
import requests

from huf.ai.deskai import studio_publish_api as api
from huf.ai.deskai.action_policy import assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError

ACTOR = "editor@example.test"
SITE = "huf.example.test"
REVISION = "2026-12-01 12:00:00"
PUBLISHED_REVISION = "2026-12-01 12:09:00"
APPROVAL_ID = "x" * 43
DRAFT = [{"componentId": "root", "componentName": "div", "children": [{"componentId": "h"}]}]
OLD = [{"componentId": "root", "componentName": "div", "children": []}]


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
			"modified": REVISION,
		},
		"action": {
			"version": 1,
			"kind": "studio_publish_page",
			"target": {"doctype": "Studio Page", "docname": "dashboard"},
			"context_id": "canvas-1",
			"expected_revision": REVISION,
			"idempotency_key": "publish-request-1",
			"args": {"app_name": "internal_tools"},
		},
	}


BUNDLE = "/files/app_builds/internal_tools/assets/studioRenderer-abc.js"
ROUTE_HTML = f'<html><script type="module" src="{BUNDLE}" crossorigin></script></html>'


def served_page(blocks):
	return SimpleNamespace(
		status_code=200, text=ROUTE_HTML, json=lambda: {"message": {"blocks": json.dumps(blocks)}}
	)


@pytest.fixture
def boundary(monkeypatch):
	settings = SimpleNamespace(
		enabled=1,
		default_agent=None,
		allowed_actions='["studio_publish_page"]',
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
	page.published = 0
	page.modified = REVISION
	page.draft_blocks = json.dumps(DRAFT)
	page.blocks = json.dumps(OLD)

	def publish(known_modified=None):
		page.published = 1
		page.blocks, page.draft_blocks = page.draft_blocks, None
		page.modified = PUBLISHED_REVISION
		return {"unresolved_variants": []}

	page.publish.side_effect = publish
	app = Mock()
	app.name = "internal_tools"
	app.route = "internal_tools"
	app.is_standard = 0

	order = Mock()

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
				path="/api/method/huf.ai.deskai.studio_publish_api.confirm_studio_publish",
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

	bindings = {}

	def binding(action, generation):
		# Like the durable store, identity and site come from the live request, never the payload.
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
	monkeypatch.setattr(api.action_claims, "save_restore_snapshot", order.save_snapshot)
	monkeypatch.setattr(api, "_can_build_bundle", lambda: True)
	order.get = Mock(side_effect=lambda url, **kwargs: served_page(DRAFT))
	monkeypatch.setattr(api.requests, "get", order.get)
	return SimpleNamespace(order=order, server=server, page=page, app=app, settings=settings)


def propose_and_confirm(boundary):
	payload = request()
	payload["approval_id"] = api.propose_studio_publish(payload)["approval_id"]
	return payload


def test_proposal_reviews_destination_and_draft_without_publishing(boundary):
	proposal = api.propose_studio_publish(json.dumps(request()))

	assert len(proposal["approval_id"]) >= 32
	assert proposal["app_route"] == "internal_tools"
	assert proposal["page_route"] == "/dashboard"
	assert proposal["reviewed_revision"] == REVISION
	assert proposal["draft_sha256"] == api._blocks_digest(DRAFT)
	boundary.page.publish.assert_not_called()
	boundary.order.db.commit.assert_not_called()


def test_confirm_reports_success_only_after_build_and_independent_served_check(boundary):
	payload = propose_and_confirm(boundary)
	boundary.order.reset_mock()
	boundary.app.build_app_bundle.side_effect = lambda: calls.append("build")
	calls = []
	boundary.order.db.commit.side_effect = lambda: calls.append("commit")
	boundary.order.get.side_effect = lambda url, **kw: (calls.append("get"), served_page(DRAFT))[1]

	result = api.confirm_studio_publish(payload)

	assert calls == ["commit", "build", "get", "get", "get"]
	assert result["status"] == "published_verified"
	assert result["build"] == "built"
	assert result["stored_revision"] == PUBLISHED_REVISION
	assert result["served"]["served_sha256"] == api._blocks_digest(DRAFT)
	assert "build_required" not in json.dumps(result)
	urls = [call.args[0] for call in boundary.order.get.call_args_list]
	assert urls[2] == "http://huf.example.test:8000" + BUNDLE
	assert result["served"]["bundle_assets"] == [BUNDLE]
	assert urls[0].startswith("http://huf.example.test:8000/api/method/frappe.studio")
	assert urls[1] == "http://huf.example.test:8000/internal_tools/dashboard"
	assert all(call.kwargs["allow_redirects"] is False for call in boundary.order.get.call_args_list)


def test_private_pages_are_checked_with_the_session_cookie_and_guest_pages_without(boundary):
	boundary.page.allow_guest = 0
	api.confirm_studio_publish(propose_and_confirm(boundary))
	assert boundary.order.get.call_args.kwargs["cookies"] == {"sid": "abc"}

	boundary.page.allow_guest = 1
	boundary.page.published = 0
	boundary.page.draft_blocks = json.dumps(DRAFT)
	boundary.page.modified = REVISION
	api.confirm_studio_publish(propose_and_confirm(boundary))
	assert boundary.order.get.call_args.kwargs["cookies"] == {}


@pytest.mark.parametrize(
	"failure",
	["build", "stale_content", "route", "no_page_data", "network", "bad_json", "bundle_404", "no_bundle"],
)
def test_confirm_never_reports_success_when_build_or_served_check_fails(boundary, failure):
	payload = propose_and_confirm(boundary)
	if failure == "build":
		boundary.app.build_app_bundle.side_effect = RuntimeError("vite failed")
	elif failure == "stale_content":
		boundary.order.get.side_effect = lambda url, **kw: served_page(OLD)
	elif failure == "route":
		boundary.order.get.side_effect = lambda url, **kw: (
			SimpleNamespace(status_code=404) if "internal_tools/dash" in url else served_page(DRAFT)
		)
	elif failure == "bundle_404":
		boundary.order.get.side_effect = lambda url, **kw: (
			SimpleNamespace(status_code=404) if url.endswith(".js") else served_page(DRAFT)
		)
	elif failure == "no_bundle":
		boundary.order.get.side_effect = lambda url, **kw: SimpleNamespace(
			status_code=200, text="<html></html>", json=served_page(DRAFT).json
		)
	elif failure == "no_page_data":
		boundary.order.get.side_effect = lambda url, **kw: SimpleNamespace(status_code=404)
	elif failure == "network":
		boundary.order.get.side_effect = requests.ConnectionError("down")
	else:
		boundary.order.get.side_effect = lambda url, **kw: SimpleNamespace(
			status_code=200, json=lambda: (_ for _ in ()).throw(ValueError("html"))
		)

	result = api.confirm_studio_publish(payload)

	# The write is already committed, so this is never an error and never a Failed outcome.
	assert result["status"] == "published_unverified"
	assert "published in the database" in result["verification_error"]
	assert result["remediation"]
	assert result["live_visibility"] == "guests"
	assert "served" not in result
	boundary.order.mark_unverified.assert_called_once_with(payload["approval_id"], "build_or_verify_failed")
	assert boundary.order.db.commit.call_count == 2


def test_unexpected_verification_crash_is_still_reported_as_published_unverified(boundary):
	payload = propose_and_confirm(boundary)
	boundary.order.get.side_effect = AttributeError("surprise")

	result = api.confirm_studio_publish(payload)

	assert result["status"] == "published_unverified"
	assert "surprise" in result["verification_error"]
	boundary.order.mark_unverified.assert_called_once()


def test_unverified_report_survives_a_missing_variants_field_and_a_failing_marker(boundary):
	review = {"reviewed_revision": "r"}
	boundary.order.mark_unverified.side_effect = RuntimeError("db gone")
	report = api._unverified("A", review, "rev", {}, "boom", SimpleNamespace(allow_guest=0))
	assert report["status"] == "published_unverified"
	assert report["unresolved_variants"] == []
	assert report["live_visibility"] == "signed_in_users"


def test_build_is_skipped_but_route_still_verified_when_the_server_cannot_build(boundary, monkeypatch):
	monkeypatch.setattr(api, "_can_build_bundle", lambda: False)
	result = api.confirm_studio_publish(propose_and_confirm(boundary))

	assert result["build"] == "not_required"
	assert result["status"] == "published_verified"
	boundary.app.build_app_bundle.assert_not_called()
	assert boundary.order.get.call_count == 2
	assert result["served"]["bundle_assets"] == []


def test_replay_of_a_claimed_approval_is_denied_and_does_not_publish_again(boundary):
	payload = propose_and_confirm(boundary)
	api.confirm_studio_publish(payload)
	# Rewind the page so only the single-claim rule can stop the replay.
	boundary.page.published, boundary.page.modified = 0, REVISION
	boundary.page.draft_blocks = json.dumps(DRAFT)
	boundary.page.publish.reset_mock()

	with pytest.raises(frappe.ValidationError, match="already been claimed"):
		api.confirm_studio_publish(payload)

	boundary.page.publish.assert_not_called()


@pytest.mark.parametrize("drift", ["generation", "disabled", "unlisted", "cutover"])
def test_policy_generation_or_disable_between_propose_and_claim_blocks_publish(boundary, drift):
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
		api.confirm_studio_publish(payload)

	boundary.page.publish.assert_not_called()
	boundary.order.db.commit.assert_not_called()
	boundary.order.get.assert_not_called()


def test_draft_apply_permission_does_not_grant_publish(boundary):
	boundary.settings.allowed_actions = '["studio_draft_text"]'

	with pytest.raises(frappe.PermissionError, match="publishing is disabled"):
		api.propose_studio_publish(request())

	boundary.order.issue.assert_not_called()


@pytest.mark.parametrize("change", ["draft", "app", "route"])
def test_content_changed_after_review_invalidates_the_approval(boundary, change):
	payload = propose_and_confirm(boundary)
	if change == "draft":
		boundary.page.draft_blocks = json.dumps([*DRAFT, {"componentId": "extra"}])
	elif change == "app":
		boundary.app.route = "other"
	else:
		boundary.page.route = "/elsewhere"

	with pytest.raises((frappe.ValidationError, frappe.PermissionError)):
		api.confirm_studio_publish(payload)

	boundary.page.publish.assert_not_called()


def test_stale_revision_is_rejected_at_proposal_and_confirmation(boundary):
	payload = propose_and_confirm(boundary)
	boundary.page.modified = "2026-12-01 12:03:00"

	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_studio_publish(payload)
	with pytest.raises(frappe.TimestampMismatchError):
		api.propose_studio_publish(request())
	boundary.order.claim.assert_not_called()

	boundary.page.publish.assert_not_called()


def test_native_stale_check_during_publish_stops_before_build(boundary):
	payload = propose_and_confirm(boundary)
	boundary.page.publish.side_effect = frappe.TimestampMismatchError("changed")

	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_studio_publish(payload)

	boundary.app.build_app_bundle.assert_not_called()
	boundary.order.db.commit.assert_not_called()


@pytest.mark.parametrize("edit", ["actor", "site", "target", "args", "kind"])
def test_approval_is_bound_to_actor_site_target_args_and_action(boundary, edit):
	payload = propose_and_confirm(boundary)
	if edit in ("actor", "site"):
		boundary.server.session.user = "other@example.test" if edit == "actor" else ACTOR
		if edit == "site":
			boundary.server.local.site = "other.test"
			payload["context"]["site"] = "other.test"
		else:
			payload["context"]["user"] = "other@example.test"
	elif edit == "target":
		payload["action"]["target"]["docname"] = "other"
		payload["context"]["docname"] = "other"
	elif edit == "args":
		payload["action"]["args"]["app_name"] = "another_app"
	else:
		payload["action"]["kind"] = "studio_draft_text"

	with pytest.raises((frappe.PermissionError, frappe.ValidationError, ContractError)):
		api.confirm_studio_publish(payload)

	boundary.page.publish.assert_not_called()


def test_expired_approval_is_denied(boundary):
	payload = propose_and_confirm(boundary)
	boundary.order.claim.side_effect = ContractError("approval expired")

	with pytest.raises(frappe.ValidationError, match="expired"):
		api.confirm_studio_publish(payload)

	boundary.page.publish.assert_not_called()


@pytest.mark.parametrize("http_request", [None, SimpleNamespace(method="POST", path="/api/method/run_agent")])
def test_confirmation_requires_its_direct_http_route(boundary, http_request):
	boundary.server.local.request = http_request

	with pytest.raises(frappe.PermissionError, match="dedicated POST endpoint"):
		api.confirm_studio_publish({**request(), "approval_id": APPROVAL_ID})

	boundary.order.claim.assert_not_called()


def test_proposal_rejects_standard_targets_and_empty_drafts(boundary):
	boundary.page.draft_blocks = None
	with pytest.raises(frappe.ValidationError, match="saved draft"):
		api.propose_studio_publish(request())
	boundary.page.is_standard = 1
	with pytest.raises(frappe.ValidationError, match="database-backed"):
		api.propose_studio_publish(request())


def test_previous_published_blocks_are_kept_on_the_approval_before_promotion(boundary):
	payload = propose_and_confirm(boundary)
	boundary.page.published = 1
	boundary.page.blocks = json.dumps(OLD)
	boundary.order.save_snapshot.side_effect = lambda *_: calls.append("snapshot")
	calls = []
	boundary.order.db.commit.side_effect = lambda: calls.append("commit")

	result = api.confirm_studio_publish(payload)

	approval_id, stored = boundary.order.save_snapshot.call_args.args
	snapshot = json.loads(stored)
	assert approval_id == payload["approval_id"]
	assert snapshot["previous_blocks"] == OLD
	assert snapshot["previous_sha256"] == api._blocks_digest(OLD)
	assert snapshot["published_sha256"] == api._blocks_digest(DRAFT)
	assert snapshot["published_revision"] == PUBLISHED_REVISION
	assert calls[:2] == ["snapshot", "commit"]
	assert result["status"] == "published_verified"


def test_unverified_publish_offers_restore_only_when_a_previous_revision_was_live(boundary):
	boundary.app.build_app_bundle.side_effect = RuntimeError("vite failed")
	payload = propose_and_confirm(boundary)
	boundary.page.published = 1
	boundary.page.blocks = json.dumps(OLD)

	result = api.confirm_studio_publish(payload)

	assert result["status"] == "published_unverified"
	assert result["restore"] == {
		"available": True,
		"source_approval_id": payload["approval_id"],
		"published_revision": PUBLISHED_REVISION,
	}

	boundary.page.published = 0
	boundary.page.draft_blocks = json.dumps(DRAFT)
	boundary.page.modified = REVISION
	boundary.order.save_snapshot.reset_mock()
	result = api.confirm_studio_publish(propose_and_confirm(boundary))
	assert result["restore"]["available"] is False
	boundary.order.save_snapshot.assert_not_called()


def test_build_killed_by_host_is_retried_then_verified(boundary, monkeypatch):
	monkeypatch.setattr(api.time, "sleep", lambda s: None)
	payload = propose_and_confirm(boundary)
	boundary.app.build_app_bundle.side_effect = [
		RuntimeError("error Command failed with exit code 143."),
		RuntimeError("Terminated"),
		None,
	]
	boundary.order.get.side_effect = lambda url, **kw: served_page(DRAFT)

	result = api.confirm_studio_publish(payload)

	assert boundary.app.build_app_bundle.call_count == 3
	assert result["status"] == "published_verified"


def test_build_killed_every_attempt_says_host_killed_it(boundary, monkeypatch):
	monkeypatch.setattr(api.time, "sleep", lambda s: None)
	payload = propose_and_confirm(boundary)
	boundary.app.build_app_bundle.side_effect = RuntimeError("exit code 143")

	result = api.confirm_studio_publish(payload)

	assert boundary.app.build_app_bundle.call_count == api.BUILD_ATTEMPTS
	assert result["status"] == "published_unverified"
	assert "killed by the host" in result["verification_error"]


def test_ordinary_build_failure_is_not_retried(boundary, monkeypatch):
	monkeypatch.setattr(api.time, "sleep", lambda s: None)
	payload = propose_and_confirm(boundary)
	boundary.app.build_app_bundle.side_effect = RuntimeError("syntax error in page")

	result = api.confirm_studio_publish(payload)

	assert boundary.app.build_app_bundle.call_count == 1
	assert "app build failed" in result["verification_error"]


@pytest.fixture(autouse=True)
def _no_backoff_sleep(monkeypatch):
	monkeypatch.setattr(api.time, "sleep", lambda s: None)
