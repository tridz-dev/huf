"""Exercise the Studio draft action boundary and its native adapter."""

# ruff: noqa: S101

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai import studio_action_api as api
from huf.ai.deskai.action_policy import assert_binding_matches, build_binding
from huf.ai.deskai.tests.test_studio_draft import target

ACTOR = "editor@example.test"
SITE = "huf.example.test"
REVISION = "2026-12-01 12:00:00"
APPROVAL_ID = "x" * 43


def request():
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "canvas-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/studio/internal_tools/dashboard",
			"doctype": "Studio Page",
			"docname": "dashboard",
			"modified": REVISION,
		},
		"action": {
			"version": 1,
			"kind": "studio_draft_text",
			"target": {"doctype": "Studio Page", "docname": "dashboard"},
			"context_id": "canvas-1",
			"expected_revision": REVISION,
			"idempotency_key": "edit-request-1",
			"args": {
				"app_name": "internal_tools",
				"section_id": "container-a1b2",
				"text_block_id": "TextBlock-c3d4",
				"text": "Daily overview",
			},
		},
	}


@pytest.fixture
def boundary(monkeypatch):
	page, app = target()
	settings = SimpleNamespace(
		enabled=1,
		default_agent=None,
		allowed_actions='["studio_draft_text"]',
		launcher_position="bottom-right",
		launcher_style="icon",
		voice_enabled=0,
		cutover_status="Suppression Verified",
		policy_generation=4,
	)
	operations = Mock()
	operations.get_doc.return_value = settings

	def throw(message, error):
		raise error(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(
			site=SITE,
			request=SimpleNamespace(
				method="POST",
				path="/api/method/huf.ai.deskai.studio_action_api.confirm_studio_draft",
			),
		),
		db=operations.db,
		get_doc=operations.get_doc,
		throw=throw,
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
	)
	monkeypatch.setattr(api, "frappe", server)
	monkeypatch.setattr(api.studio_draft, "studio_draft_supported", lambda: True)
	operations.load_target.return_value = (page, app)
	monkeypatch.setattr(api.studio_draft, "_load_target", operations.load_target)
	operations.attach_mock(page.save_draft, "save_draft")

	bindings = {}

	def binding(action, policy_generation):
		return build_binding(
			action, actor=ACTOR, site=SITE, policy_generation=policy_generation, expires_at=1200
		)

	def issue(action, *, policy_generation):
		bindings[APPROVAL_ID] = binding(action, policy_generation)
		return APPROVAL_ID

	def claim(approval_id, action, *, policy_generation):
		assert_binding_matches(bindings[approval_id], binding(action, policy_generation), now=1000)

	operations.issue.side_effect = issue
	operations.claim.side_effect = claim
	monkeypatch.setattr(api.action_claims, "issue_approval", operations.issue)
	monkeypatch.setattr(api.action_claims, "claim_approval", operations.claim)
	monkeypatch.setattr(api.action_claims, "recorded_outcome", lambda _id: nullcontext())
	return operations, server, page, app, settings


def test_proposal_reviews_exact_text_without_a_studio_write(boundary):
	operations, _, page, _, _ = boundary
	payload = request()
	proposal = api.propose_studio_draft(json.dumps(payload))

	assert proposal == {
		"version": 1,
		"approval_id": APPROVAL_ID,
		"before_text": "Current overview",
		"after_text": "Daily overview",
	}
	operations.issue.assert_called_once_with(payload["action"], policy_generation=4)
	operations.load_target.assert_called_once_with("internal_tools", "dashboard", for_update=False)
	page.save_draft.assert_not_called()
	page.publish.assert_not_called()


def test_confirmation_locks_policy_claims_exact_action_then_saves_native_draft(boundary):
	operations, _, page, _, _ = boundary
	payload = request()
	proposal = api.propose_studio_draft(payload)
	operations.reset_mock()
	payload["approval_id"] = proposal["approval_id"]

	result = api.confirm_studio_draft(payload)

	operations.db.get_value.assert_called_once_with("DocType", api.SETTINGS_DOCTYPE, "name", for_update=True)
	operations.get_doc.assert_called_once_with(api.SETTINGS_DOCTYPE, api.SETTINGS_DOCTYPE, for_update=True)
	operations.claim.assert_called_once_with(APPROVAL_ID, payload["action"], policy_generation=4)
	operations.load_target.assert_called_once_with("internal_tools", "dashboard", for_update=True)
	assert [call[0] for call in operations.mock_calls] == [
		"db.get_value",
		"get_doc",
		"claim",
		"load_target",
		"save_draft",
	]
	assert result["draft_only"] is True
	assert '"text":"Daily overview"' in page.save_draft.call_args.args[0]
	assert page.save_draft.call_args.kwargs == {"known_modified": REVISION}
	page.publish.assert_not_called()


@pytest.mark.parametrize("drift", ["text", "generation", "disabled", "unlisted", "cutover"])
def test_confirmation_rejects_changed_arguments_or_policy(boundary, drift):
	operations, _, page, _, settings = boundary
	payload = request()
	payload["approval_id"] = api.propose_studio_draft(payload)["approval_id"]
	if drift == "text":
		payload["action"]["args"]["text"] = "Different text"
	elif drift == "generation":
		settings.policy_generation += 1
	elif drift == "disabled":
		settings.enabled = 0
	elif drift == "unlisted":
		settings.allowed_actions = "[]"
	else:
		settings.cutover_status = "Cutover Required"

	with pytest.raises((frappe.PermissionError, frappe.ValidationError)):
		api.confirm_studio_draft(payload)

	page.save_draft.assert_not_called()
	if drift in ("disabled", "unlisted", "cutover"):
		operations.claim.assert_not_called()


@pytest.mark.parametrize("failure", ["permission", "stale"])
def test_confirmation_rechecks_page_permissions_and_revision(boundary, failure):
	operations, _, page, _, _ = boundary
	payload = request()
	payload["approval_id"] = api.propose_studio_draft(payload)["approval_id"]
	if failure == "stale":
		error = frappe.TimestampMismatchError
		page.reject_if_stale.side_effect = error
	else:
		error = frappe.PermissionError
		page.check_permission.side_effect = error

	with pytest.raises(error):
		api.confirm_studio_draft(payload)

	operations.claim.assert_called_once()
	page.save_draft.assert_not_called()
	operations.db.commit.assert_not_called()


@pytest.mark.parametrize("forgery", ["guest", "user", "site", "target", "revision", "method"])
def test_proposal_rejects_untrusted_context_and_generic_action_arguments(boundary, forgery):
	operations, server, _, _, _ = boundary
	payload = request()
	if forgery == "guest":
		server.session.user = "Guest"
	elif forgery in ("user", "site"):
		payload["context"][forgery] = "other"
	elif forgery == "target":
		payload["action"]["target"]["docname"] = "unrelated"
	elif forgery == "revision":
		payload["context"]["modified"] = "2026-12-01 15:30:00"
	else:
		payload["action"]["args"]["method"] = "publish"

	with pytest.raises((frappe.AuthenticationError, frappe.PermissionError, frappe.ValidationError)):
		api.propose_studio_draft(payload)

	operations.get_doc.assert_not_called()
	operations.issue.assert_not_called()


@pytest.mark.parametrize("standard_target", ["app", "page"])
def test_proposal_excludes_standard_studio_targets(boundary, standard_target):
	operations, _, page, app, _ = boundary
	target_doc = page if standard_target == "page" else app
	target_doc.is_standard = 1

	with pytest.raises(frappe.ValidationError, match="database-backed"):
		api.propose_studio_draft(request())

	operations.issue.assert_not_called()
	page.save_draft.assert_not_called()


@pytest.mark.parametrize("http_request", [None, SimpleNamespace(method="POST", path="/api/method/run_agent")])
def test_confirmation_requires_its_direct_http_route(boundary, http_request):
	operations, server, _, _, _ = boundary
	server.local.request = http_request

	with pytest.raises(frappe.PermissionError, match="dedicated POST endpoint"):
		api.confirm_studio_draft({**request(), "approval_id": APPROVAL_ID})

	operations.claim.assert_not_called()
